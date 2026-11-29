"""Dense boundary refinement, long-game splitting, and post-game end extension."""

import logging
import os
from typing import Dict, List, Optional

from app.services.claude import current_api_key
from app.services.progress import update_progress
from app.workers.detection.constants import (
    CLAUDE_BATCH_SIZE,
    DENSE_INTERVAL,
    DENSE_WINDOW,
    EXTRACTION_WIDTH,
    GAMEPLAY_STATE,
    MIN_GAME_DURATION,
    POST_GAME_STATES,
    PRE_GAME_STATES,
    RANK_SUMMARY_STATE,
    RESULT_MAP,
    RESULT_STATES,
    SPLIT_SCAN_INTERVAL,
    SPLIT_SCAN_THRESHOLD,
)
from app.workers.detection.assembly import frame_result
from app.workers.detection.classify import classify_frames_with_claude
from app.workers.detection.frames import extract_frames_at_interval

logger = logging.getLogger(__name__)


def refine_boundaries_dense(
    video_path: str,
    games: List[Dict],
    work_dir: str,
    job_id: Optional[str] = None,
    video_duration: Optional[float] = None,
) -> List[Dict]:
    """Refine game boundaries by sampling densely around each boundary.

    Collects frames from ALL game boundaries into a single batch, classifies
    them in one (or few) Claude calls, then dispatches results back to each
    game. This cuts per-call overhead from O(2 * N_games) to O(1).
    """
    if not games or not current_api_key():
        return games

    logger.info(f"=== Dense boundary refinement for {len(games)} games ===")

    # ── Phase 1: Extract all boundary frames in parallel ──
    boundary_jobs: List[Dict] = []  # Metadata for each boundary region
    all_frames = []                  # Combined frames for batch classification

    from concurrent.futures import ThreadPoolExecutor as _ExtractPool, as_completed as _as_completed

    def _extract_boundary(spec):
        """Extract frames for one boundary region."""
        idx, boundary_type, center_ts = spec
        refine_dir = os.path.join(work_dir, f"refine_{idx}_{boundary_type}")
        os.makedirs(refine_dir, exist_ok=True)

        extract_start = max(0, center_ts - DENSE_WINDOW)
        extract_end = center_ts + DENSE_WINDOW

        try:
            frames, _ = extract_frames_at_interval(
                video_path, refine_dir,
                interval=DENSE_INTERVAL,
                width=EXTRACTION_WIDTH,
                start_time=extract_start,
                end_time=extract_end,
                video_duration=video_duration,
            )
            if frames and len(frames) > CLAUDE_BATCH_SIZE:
                step = max(1, len(frames) // CLAUDE_BATCH_SIZE)
                frames = frames[::step][:CLAUDE_BATCH_SIZE]
            return spec, frames or []
        except Exception as e:
            logger.warning(f"Frame extraction failed game {idx} {boundary_type}: {e}")
            return spec, []

    # Build extraction specs for all boundaries
    extract_specs = []
    for idx, game in enumerate(games):
        extract_specs.append((idx, "start", game["start_ts"]))
        extract_specs.append((idx, "end", game["end_ts"]))

    # Extract in parallel
    extracted = {}
    with _ExtractPool(max_workers=min(len(extract_specs), 4)) as pool:
        futures = {pool.submit(_extract_boundary, spec): spec for spec in extract_specs}
        for future in _as_completed(futures):
            spec, frames = future.result()
            extracted[spec] = frames

    # Collect all frames and track which belong to which boundary.
    # Deduplicate frames by timestamp — overlapping boundaries (game 1 end
    # and game 2 start) may extract the same timestamps independently.
    seen_timestamps = {}  # timestamp -> index in all_frames
    for spec in extract_specs:
        frames = extracted.get(spec, [])
        if not frames:
            continue

        deduped_indices = []
        for frame in frames:
            ts = frame[1]  # (frame_idx, timestamp, frame_path)
            if ts not in seen_timestamps:
                seen_timestamps[ts] = len(all_frames)
                all_frames.append(frame)
            deduped_indices.append(seen_timestamps[ts])

        boundary_jobs.append({
            "game_idx": spec[0],
            "boundary_type": spec[1],
            "center_ts": spec[2],
            "frame_indices": deduped_indices,  # indices into all_frames
        })

    if not all_frames:
        return games

    logger.info(
        f"Collected {len(all_frames)} frames across {len(boundary_jobs)} boundaries "
        f"(batching into single classification call)"
    )

    # ── Phase 2: Classify all boundary frames in one batch ──
    if job_id:
        update_progress(
            job_id, "refining", "Refining game boundaries",
            current=0, total=len(games),
            detail=f"Classifying {len(all_frames)} boundary frames...",
        )

    all_classifications = classify_frames_with_claude(
        all_frames,
        context_hint="These frames are from dense sampling around game start and end boundaries.",
    )

    if not all_classifications:
        return games

    # Build a lookup from timestamp to classification
    cls_by_ts = {c["timestamp"]: c for c in all_classifications}

    # ── Phase 3: Dispatch results and refine each boundary ──
    # Save originals BEFORE any refinement so revert has clean values
    refined_games = [dict(g) for g in games]
    for rg in refined_games:
        rg["_orig_start"] = rg["start_ts"]
        rg["_orig_end"] = rg["end_ts"]

    for bj in boundary_jobs:
        game_idx = bj["game_idx"]
        boundary_type = bj["boundary_type"]

        # Get timestamps for this boundary from the deduped index list
        boundary_timestamps = {all_frames[i][1] for i in bj["frame_indices"]}

        # Filter classifications to this boundary's timestamps
        boundary_cls = [c for c in all_classifications if c["timestamp"] in boundary_timestamps]
        if not boundary_cls:
            continue

        sorted_c = sorted(boundary_cls, key=lambda x: x["timestamp"])
        new_ts = _find_boundary_point(sorted_c, boundary_type)

        if boundary_type == "end":
            _apply_end_result(refined_games[game_idx], game_idx, sorted_c)

        if new_ts is not None:
            game = refined_games[game_idx]
            old_ts = game["start_ts"] if boundary_type == "start" else game["end_ts"]
            if new_ts != old_ts:
                if boundary_type == "start":
                    game["start_ts"] = new_ts
                else:
                    game["end_ts"] = new_ts
                logger.info(
                    f"Game {game_idx}: refined {boundary_type} {old_ts:.1f}→{new_ts:.1f}s"
                )

    # Validate: end must be after start — revert to pre-refinement values
    for g in refined_games:
        if g["end_ts"] <= g["start_ts"]:
            logger.warning(
                f"Refinement produced invalid boundary (end {g['end_ts']:.1f} <= "
                f"start {g['start_ts']:.1f}), reverting to originals"
            )
            g["start_ts"] = g["_orig_start"]
            g["end_ts"] = g["_orig_end"]

    # Clean up internal keys
    for g in refined_games:
        g.pop("_orig_start", None)
        g.pop("_orig_end", None)

    if job_id:
        update_progress(
            job_id, "refining", "Refining game boundaries",
            current=len(games), total=len(games),
            detail=f"Refined {len(games)} game boundaries",
        )

    return refined_games


def _apply_end_result(game: Dict, game_idx: int, sorted_cls: List[Dict]) -> None:
    """Record the result seen in the dense frames around a game's end.

    Coarse sampling can miss the few-second result banner; the dense pass
    samples every few seconds and usually catches it. Only fills a missing
    result, and clears the review flag only when the missing result was the
    reason for it.
    """
    seen = None
    for c in sorted_cls:
        result = frame_result(c)
        if result and c.get("confidence") != "low":
            seen = (result, c["timestamp"], c["state"])
            if c["state"] in RESULT_STATES:
                break  # the banner beats a later rank screen
    if seen is None:
        return
    result, ts, state = seen
    current = game.get("game_result")
    if current is None:
        game["game_result"] = result
        if game.get("review_reason") == "no_result":
            game["needs_review"] = False
            game["review_reason"] = None
        logger.info(f"Game {game_idx}: result {result} from dense {state}@{ts:.0f}s")
    elif current != result:
        logger.warning(
            f"Game {game_idx}: dense {state}@{ts:.0f}s shows {result}, "
            f"keeping anchored result {current}"
        )


def _find_boundary_point(sorted_cls: List[Dict], boundary_type: str) -> Optional[float]:
    """Extract the precise boundary timestamp from classified frames."""
    if boundary_type == "start":
        last_hs = None
        first_gp = None
        for c in sorted_cls:
            if c["state"] == "hero_select":
                last_hs = c["timestamp"]
            if c["state"] == GAMEPLAY_STATE and first_gp is None:
                first_gp = c["timestamp"]
                break
        if last_hs is not None:
            return last_hs
        if first_gp is not None:
            return first_gp
    else:  # end
        for c in sorted_cls:
            if c["state"] in RESULT_STATES:
                return c["timestamp"] + 3.0
        for c in sorted_cls:
            if c["state"] == "potg":
                return c["timestamp"] + 10.0
    return None


# Evidence that a hero select starts a new match rather than a side swap.
NEW_MATCH_PREGAME_WINDOW = 60.0    # map vote / bans just before it
NEW_MATCH_POSTGAME_WINDOW = 120.0  # previous match's post-game screens


def new_match_hero_selects(sorted_cls: List[Dict]) -> List[Dict]:
    """Hero-select frames that start a new match.

    Escort and Hybrid maps show hero select again mid-match when teams swap
    sides, straight after gameplay. A new match is preceded by a map vote or
    bans, or by the previous match's post-game screens. Consecutive
    hero-select frames count once.
    """
    picks = []
    for i, c in enumerate(sorted_cls):
        if c["state"] != "hero_select":
            continue
        if i > 0 and sorted_cls[i - 1]["state"] == "hero_select":
            continue
        ts = c["timestamp"]
        for prev in reversed(sorted_cls[:i]):
            age = ts - prev["timestamp"]
            if age > NEW_MATCH_POSTGAME_WINDOW:
                break
            state = prev["state"]
            if state in ("map_vote", "hero_ban") and age <= NEW_MATCH_PREGAME_WINDOW:
                picks.append(c)
                break
            if state in POST_GAME_STATES or state in RESULT_STATES:
                picks.append(c)
                break
            if state == GAMEPLAY_STATE and age <= NEW_MATCH_PREGAME_WINDOW:
                break  # straight out of gameplay: side swap
    return picks


def split_long_games(
    video_path: str,
    games: List[Dict],
    work_dir: str,
    job_id: Optional[str] = None,
    threshold: Optional[float] = None,
    video_duration: Optional[float] = None,
) -> List[Dict]:
    """Scan interior of long games for missed result anchors.

    The coarse sampling can miss brief victory/defeat screens (~5s on screen),
    causing two adjacent games to merge into one long block. This function
    densely samples the middle of any game over the threshold to find
    missed results and split the game accordingly.
    """
    if not games or not current_api_key():
        return games

    if threshold is None:
        threshold = SPLIT_SCAN_THRESHOLD

    result_games: List[Dict] = []

    for idx, game in enumerate(games):
        duration = game["end_ts"] - game["start_ts"]

        if duration < threshold:
            result_games.append(game)
            continue

        logger.info(
            f"Game {idx}: {duration:.0f}s exceeds {threshold:.0f}s — "
            f"scanning interior for missed results"
        )

        if job_id:
            update_progress(
                job_id, "refining", "Splitting long games",
                current=idx + 1, total=len(games),
                detail=f"Game {idx + 1}: scanning {duration/60:.0f}min block for missed game boundaries",
            )

        # Sample the interior (skip first 90s and last 30s)
        scan_start = game["start_ts"] + 90
        scan_end = game["end_ts"] - 30

        if scan_end - scan_start < 60:
            result_games.append(game)
            continue

        split_dir = os.path.join(work_dir, f"split_{idx}")
        os.makedirs(split_dir, exist_ok=True)

        try:
            frames, _ = extract_frames_at_interval(
                video_path, split_dir,
                interval=SPLIT_SCAN_INTERVAL,
                width=EXTRACTION_WIDTH,
                start_time=scan_start,
                end_time=scan_end,
                video_duration=video_duration,
            )

            if not frames:
                result_games.append(game)
                continue

            classifications = classify_frames_with_claude(
                frames,
                context_hint=(
                    "This is a dense scan of a long gameplay segment looking for "
                    "MISSED victory/defeat/draw screens, post-game screens (POTG, stats, "
                    "endorsement), or hero_select screens that would indicate a new game "
                    "starting within this segment. Pay extra attention to result states. "
                    "NOTE: 'round_transition' screens (ROUND COMPLETE, SWITCHING SIDES) "
                    "occur WITHIN a single match and are NOT game boundaries."
                ),
            )

            if not classifications:
                result_games.append(game)
                continue

            # Look for result anchors in the interior
            sorted_c = sorted(classifications, key=lambda x: x["timestamp"])
            split_points: List[Dict] = []

            for c in sorted_c:
                if c["state"] in RESULT_STATES:
                    split_points.append(c)
                    logger.info(
                        f"  Found missed {c['state']} at {c['timestamp']:.0f}s!"
                    )

            if not split_points:
                for c in new_match_hero_selects(sorted_c):
                    split_points.append(c)
                    logger.info(
                        f"  Found hero_select at {c['timestamp']:.0f}s "
                        f"(indicates new game start)"
                    )

            if not split_points:
                logger.info(f"  No split points found — keeping as single game")
                result_games.append(game)
                continue

            # Split the game at each split point
            split_points.sort(key=lambda c: c["timestamp"])
            current_start = game["start_ts"]

            for sp in split_points:
                sp_ts = sp["timestamp"]
                sp_state = sp["state"]

                if sp_state in RESULT_STATES:
                    sub_end = sp_ts + 5.0

                    for c in sorted_c:
                        if c["timestamp"] > sp_ts and c["timestamp"] < sp_ts + 90:
                            if c["state"] in POST_GAME_STATES:
                                sub_end = c["timestamp"] + 10.0
                            elif c["state"] in {"hero_select", GAMEPLAY_STATE}:
                                break

                    sub_duration = sub_end - current_start
                    if sub_duration >= MIN_GAME_DURATION:
                        result_games.append({
                            "start_ts": current_start,
                            "end_ts": sub_end,
                            "game_result": RESULT_MAP.get(sp_state),
                            "hero": None,
                            "map_name": None,
                            "needs_review": False,
                            "gameplay_frames": 0,
                        })
                        logger.info(
                            f"  Split: game [{current_start:.0f}s - {sub_end:.0f}s] "
                            f"({sub_duration:.0f}s) result={sp_state}"
                        )

                    next_start = sub_end
                    for c in sorted_c:
                        if c["timestamp"] > sp_ts + 5:
                            if c["state"] == "hero_select":
                                next_start = c["timestamp"]
                                break
                            elif c["state"] == GAMEPLAY_STATE:
                                next_start = c["timestamp"]
                                break
                    current_start = next_start

                elif sp_state == "hero_select":
                    sub_end = sp_ts - 5.0
                    sub_duration = sub_end - current_start

                    if sub_duration >= MIN_GAME_DURATION:
                        result_games.append({
                            "start_ts": current_start,
                            "end_ts": sub_end,
                            "game_result": None,
                            "hero": None,
                            "map_name": None,
                            "needs_review": True,
                            "review_reason": "no_result",
                            "gameplay_frames": 0,
                        })
                        logger.info(
                            f"  Split: game [{current_start:.0f}s - {sub_end:.0f}s] "
                            f"({sub_duration:.0f}s) result=unknown"
                        )
                    current_start = sp_ts

            # Remaining segment after last split
            remaining_duration = game["end_ts"] - current_start
            if remaining_duration >= MIN_GAME_DURATION:
                result_games.append({
                    "start_ts": current_start,
                    "end_ts": game["end_ts"],
                    "game_result": game.get("game_result"),
                    "hero": None,
                    "map_name": None,
                    "needs_review": game.get("needs_review", False),
                    "review_reason": game.get("review_reason"),
                    "gameplay_frames": 0,
                })
                logger.info(
                    f"  Split: remainder [{current_start:.0f}s - {game['end_ts']:.0f}s] "
                    f"({remaining_duration:.0f}s)"
                )

        except Exception as e:
            logger.warning(f"Split scan failed for game {idx}: {e}")
            result_games.append(game)

    result_games.sort(key=lambda g: g["start_ts"])
    if len(result_games) != len(games):
        logger.info(
            f"Split scan: {len(games)} games → {len(result_games)} games"
        )
    return result_games


def extend_game_ends(
    video_path: str,
    games: List[Dict],
    work_dir: str,
    video_duration: Optional[float] = None,
) -> List[Dict]:
    """Extend game ends to include the full post-game sequence.

    After a result screen, there's typically POTG (15-20s), stats (10-15s),
    endorsement (5-10s), and cards (5-10s). Collects all extension frames
    across games into one batch classification call for efficiency.
    """
    if not games or not current_api_key():
        return games

    extendable = [(i, g) for i, g in enumerate(games) if g.get("game_result")]
    if not extendable:
        return list(games)

    # ── Phase 1: Extract extension frames in parallel ──
    from concurrent.futures import ThreadPoolExecutor as _ExtractPool, as_completed as _as_completed

    def _extract_extension(idx_game):
        idx, game = idx_game
        extend_dir = os.path.join(work_dir, f"extend_{idx}")
        os.makedirs(extend_dir, exist_ok=True)
        try:
            frames, _ = extract_frames_at_interval(
                video_path, extend_dir,
                interval=3.0,
                width=EXTRACTION_WIDTH,
                start_time=game["end_ts"],
                end_time=game["end_ts"] + 90,
                video_duration=video_duration,
            )
            return (idx, game), frames or []
        except Exception as e:
            logger.warning(f"Extension frame extraction failed game {idx}: {e}")
            return (idx, game), []

    extracted = {}
    with _ExtractPool(max_workers=min(len(extendable), 4)) as pool:
        futures = {pool.submit(_extract_extension, ig): ig for ig in extendable}
        for future in _as_completed(futures):
            key, frames = future.result()
            extracted[key[0]] = frames  # key by game index

    # ── Phase 2: Collect all extension frames (deduplicate by timestamp) ──
    extension_jobs = []
    all_frames = []
    seen_timestamps = {}

    for idx, game in extendable:
        frames = extracted.get(idx, [])
        if not frames:
            continue

        indices = []
        for frame in frames:
            ts = frame[1]
            if ts not in seen_timestamps:
                seen_timestamps[ts] = len(all_frames)
                all_frames.append(frame)
            indices.append(seen_timestamps[ts])

        extension_jobs.append({
            "game_idx": idx,
            "end_ts": game["end_ts"],
            "frame_indices": indices,
        })

    if not all_frames:
        return list(games)

    logger.info(
        f"Extending {len(extension_jobs)} game ends: "
        f"{len(all_frames)} frames in single batch"
    )

    # ── Phase 3: Classify all extension frames in one call ──
    all_classifications = classify_frames_with_claude(
        all_frames,
        context_hint=(
            "These frames are from AFTER a game result. Look for post-game screens "
            "(POTG, stats, endorsement, cards) vs. menu/queue/hero_select (which "
            "indicates a new game)."
        ),
    )

    if not all_classifications:
        return list(games)

    # ── Phase 4: Dispatch results to each game ──
    results = [dict(g) for g in games]

    for ej in extension_jobs:
        game_idx = ej["game_idx"]
        end_ts = ej["end_ts"]

        ext_timestamps = {all_frames[i][1] for i in ej["frame_indices"]}

        ext_cls = [c for c in all_classifications if c["timestamp"] in ext_timestamps]
        if not ext_cls:
            continue

        sorted_c = sorted(ext_cls, key=lambda x: x["timestamp"])

        new_end = end_ts
        for c in sorted_c:
            state = c["state"]
            if state == RANK_SUMMARY_STATE:
                break  # a minute-long static menu; keep it out of the clip
            if state in POST_GAME_STATES or state in RESULT_STATES:
                new_end = c["timestamp"] + 5.0
            elif state in PRE_GAME_STATES or state == GAMEPLAY_STATE or state in {"main_menu", "queue"}:
                break

        if new_end > end_ts:
            logger.info(
                f"Game {game_idx}: extended end {end_ts:.0f}s → {new_end:.0f}s "
                f"(+{new_end - end_ts:.0f}s post-game)"
            )

        results[game_idx]["end_ts"] = new_end

    return results
