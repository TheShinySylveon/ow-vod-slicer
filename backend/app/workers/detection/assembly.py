"""Anchor-based game assembly and orphan gameplay detection."""

import logging
from typing import Dict, List, Optional, Tuple

from app.workers.detection.constants import (
    GAMEPLAY_STATE,
    MAX_GAME_DURATION,
    MID_GAME_STATES,
    MIN_GAME_DURATION,
    POST_GAME_STATES,
    PRE_GAME_STATES,
    RANK_SUMMARY_STATE,
    RESULT_MAP,
    RESULT_STATES,
)

logger = logging.getLogger(__name__)

# A rank screen within this many seconds after a result banner belongs to the
# same match, so it never creates a second game.
SUMMARY_BANNER_WINDOW = 180.0
# Rank-screen frames closer together than this are one screen.
SUMMARY_RUN_GAP = 120.0
# Mid-match states an orphan gameplay stretch may cross (side swaps, round
# breaks), and how long such a break may last.
ORPHAN_BRIDGE_STATES = MID_GAME_STATES | {"hero_select", "waiting"}
ORPHAN_MAX_BRIDGE_GAP = 90.0


def frame_result(c: Dict) -> Optional[str]:
    """Result shown by a frame: a result banner, or a rank screen's "result" field."""
    state = c.get("state")
    if state in RESULT_STATES:
        return RESULT_MAP.get(state)
    if state == RANK_SUMMARY_STATE:
        value = c.get("result")
        if isinstance(value, str):
            return RESULT_MAP.get(value.strip().lower())
    return None


def _rank_summary_anchors(sorted_cls: List[Dict], banner_ts: List[float]) -> List[Dict]:
    """Fallback anchors from post-match rank screens.

    The result banner is on screen for only a few seconds, so coarse sampling
    often misses it. The rank screen that follows stays up for a minute or
    more. Each run of rank-screen frames becomes one anchor, unless a banner
    anchor already covers that match. The anchor sits at the start of the
    post-game sequence (the first frame after the match's last gameplay), so
    the game ends where the match did, not after the rank screen.
    """
    runs: List[List[int]] = []
    for i, c in enumerate(sorted_cls):
        if c["state"] != RANK_SUMMARY_STATE:
            continue
        if runs and c["timestamp"] - sorted_cls[runs[-1][-1]]["timestamp"] <= SUMMARY_RUN_GAP:
            runs[-1].append(i)
        else:
            runs.append([i])

    anchors = []
    for run in runs:
        first_ts = sorted_cls[run[0]]["timestamp"]
        if any(first_ts - SUMMARY_BANNER_WINDOW <= ts <= first_ts for ts in banner_ts):
            continue
        votes: Dict[str, int] = {}
        confident = False
        for i in run:
            result = frame_result(sorted_cls[i])
            if result:
                votes[result] = votes.get(result, 0) + 1
                confident = confident or sorted_cls[i].get("confidence") != "low"
        if not votes or not confident:
            continue
        result = max(votes, key=votes.get)

        # Walk back over post-game screens to just after the last gameplay.
        start = run[0]
        while start > 0:
            prev = sorted_cls[start - 1]
            if prev["state"] in RESULT_STATES or prev["state"] in PRE_GAME_STATES:
                break
            if prev["state"] == GAMEPLAY_STATE or prev["state"] in MID_GAME_STATES:
                break
            if prev["timestamp"] < first_ts - SUMMARY_RUN_GAP:
                break
            start -= 1

        anchors.append({
            "idx": start,
            "ts": sorted_cls[start]["timestamp"],
            "result": result,
            "label": f"{result} (rank screen @{first_ts:.0f}s)",
        })
    return anchors


def _extract_hero_and_map(
    sorted_cls: List[Dict],
    start_ts: float,
    end_ts: float,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Extract the most-mentioned hero, map name, and game mode from frames.

    Claude optionally returns 'hero' and 'map_name' per frame. We collect all
    non-null values within [start_ts, end_ts] and pick the most common one
    (majority vote).

    Game mode is inferred: if any frame shows 'hero_ban', it's competitive.
    """
    hero_counts: Dict[str, int] = {}
    map_counts: Dict[str, int] = {}
    has_hero_ban = False

    for c in sorted_cls:
        ts = c.get("timestamp", 0)
        if ts < start_ts - 10 or ts > end_ts + 10:
            continue

        state = c.get("state")
        if state == "hero_ban":
            has_hero_ban = True

        hero = c.get("hero")
        if hero and isinstance(hero, str) and hero.lower() not in ("null", "none", "unknown", ""):
            normalized = hero.strip().title()
            hero_counts[normalized] = hero_counts.get(normalized, 0) + 1

        map_name = c.get("map_name")
        if map_name and isinstance(map_name, str) and map_name.lower() not in ("null", "none", "unknown", ""):
            normalized = map_name.strip().title()
            map_counts[normalized] = map_counts.get(normalized, 0) + 1

    best_hero = max(hero_counts, key=hero_counts.get) if hero_counts else None
    best_map = max(map_counts, key=map_counts.get) if map_counts else None
    game_mode = "competitive" if has_hero_ban else None

    return best_hero, best_map, game_mode


def build_games_from_classifications(
    classifications: List[Dict],
    video_duration: float,
) -> List[Dict]:
    """Assemble games using result-anchored detection.

    Strategy:
      1. Find all RESULT anchors (victory/defeat/draw)
      2. For each anchor, scan backwards to find game start:
         - hero_select after previous game's end, or first gameplay
      3. Validate: game must have gameplay frames
      4. Also detect orphan gameplay stretches (no result visible)
    """
    if not classifications:
        return []

    sorted_cls = sorted(classifications, key=lambda c: c.get("timestamp", 0.0))

    # Debug: log full timeline
    logger.debug(f"=== Classification timeline ({len(sorted_cls)} frames) ===")
    for c in sorted_cls:
        ts = c["timestamp"]
        hrs = int(ts // 3600)
        mins = int((ts % 3600) // 60)
        secs = int(ts % 60)
        logger.debug(
            f"  {hrs}:{mins:02d}:{secs:02d} ({ts:>8.1f}s)  "
            f"{c['state']:<16s}  conf={c.get('confidence', '?')}"
        )

    # ── Find result anchors with confidence filtering ──
    result_anchors = []
    for i, c in enumerate(sorted_cls):
        if c["state"] in RESULT_STATES:
            confidence = c.get("confidence", "medium")
            if confidence == "low":
                # Low-confidence result needs corroboration: check if adjacent
                # frames show post-game states (potg, stats, endorsement, cards)
                corroborated = False
                for j in range(max(0, i - 2), min(len(sorted_cls), i + 5)):
                    if j == i:
                        continue
                    adj_state = sorted_cls[j]["state"]
                    if adj_state in POST_GAME_STATES or adj_state in RESULT_STATES:
                        corroborated = True
                        break
                if not corroborated:
                    logger.info(
                        f"Skipping low-confidence {c['state']}@{c['timestamp']:.0f}s "
                        f"(no corroboration from adjacent frames)"
                    )
                    continue
            result_anchors.append({
                "idx": i, "ts": c["timestamp"],
                "result": RESULT_MAP.get(c["state"]), "label": c["state"],
            })

    result_anchors += _rank_summary_anchors(sorted_cls, [a["ts"] for a in result_anchors])
    result_anchors.sort(key=lambda a: a["idx"])

    logger.info(
        f"Found {len(result_anchors)} result anchors: "
        + ", ".join(f"{a['label']}@{a['ts']:.0f}s" for a in result_anchors)
    )

    # ── Build games from anchors ──
    detected_games: List[Dict] = []
    used_ranges: List[Tuple[float, float]] = []

    for anchor in result_anchors:
        cls_idx = anchor["idx"]
        anchor_ts = anchor["ts"]
        anchor_result = anchor["result"]

        # Search floor: after previous game's end
        search_floor = 0.0
        if used_ranges:
            search_floor = max(r[1] for r in used_ranges) + 5.0

        # Scan backwards for game start
        game_start_ts = None
        first_gameplay_ts = None
        last_hero_select_ts = None
        has_gameplay = False
        gameplay_count = 0

        for j in range(cls_idx - 1, -1, -1):
            c = sorted_cls[j]
            ts = c["timestamp"]

            if ts < search_floor:
                break

            state = c["state"]

            # Stop at another result (previous game)
            if state in RESULT_STATES:
                break

            # Stop at far-away post-game states
            if state in POST_GAME_STATES and ts < anchor_ts - 90:
                break

            # Map vote / bans come before this match's first hero select:
            # anything earlier belongs to something else.
            if state in ("map_vote", "hero_ban") and last_hero_select_ts is not None:
                break

            if state == "hero_select":
                last_hero_select_ts = ts

            if state == GAMEPLAY_STATE:
                first_gameplay_ts = ts
                has_gameplay = True
                gameplay_count += 1

            # round_transition is an in-game state, not a boundary
            if state in MID_GAME_STATES:
                has_gameplay = True

        # Also scan forward from start to anchor for gameplay count
        scan_start = max(0, cls_idx - 100)
        for j in range(scan_start, cls_idx):
            c = sorted_cls[j]
            if c["timestamp"] < search_floor:
                continue
            if c["state"] == GAMEPLAY_STATE:
                has_gameplay = True
                gameplay_count += 1

        # Determine start
        if last_hero_select_ts is not None:
            game_start_ts = last_hero_select_ts
        elif first_gameplay_ts is not None:
            game_start_ts = first_gameplay_ts
        else:
            logger.warning(
                f"Result {anchor['label']}@{anchor_ts:.0f}s: "
                f"no hero_select or gameplay found — skipping"
            )
            continue

        # Game end = result + buffer
        game_end_ts = anchor_ts + 5.0

        # Include POTG if present
        for j in range(cls_idx + 1, min(cls_idx + 15, len(sorted_cls))):
            c = sorted_cls[j]
            if c["state"] == "potg" and c["timestamp"] < anchor_ts + 90:
                game_end_ts = c["timestamp"] + 10.0
                break
            elif c["state"] in RESULT_STATES:
                break

        # ── Validate ──
        duration = game_end_ts - game_start_ts

        if duration < MIN_GAME_DURATION:
            logger.info(
                f"Skipping short game [{game_start_ts:.0f}s - {game_end_ts:.0f}s] "
                f"({duration:.0f}s < {MIN_GAME_DURATION}s)"
            )
            continue

        if not has_gameplay:
            logger.info(
                f"Skipping game with no gameplay: "
                f"[{game_start_ts:.0f}s - {game_end_ts:.0f}s]"
            )
            continue

        needs_review = duration > MAX_GAME_DURATION
        if needs_review:
            logger.warning(
                f"Game [{game_start_ts:.0f}s - {game_end_ts:.0f}s] exceeds "
                f"{MAX_GAME_DURATION}s — flagged for review"
            )
            game_end_ts = game_start_ts + MAX_GAME_DURATION

        # Extract hero and map from classified frames in this game's range
        hero, map_name, game_mode = _extract_hero_and_map(sorted_cls, game_start_ts, game_end_ts)

        detected_games.append({
            "start_ts": game_start_ts,
            "end_ts": game_end_ts,
            "game_result": anchor_result,
            "hero": hero,
            "map_name": map_name,
            "game_mode": game_mode,
            "needs_review": needs_review,
            "gameplay_frames": gameplay_count,
        })
        used_ranges.append((game_start_ts, game_end_ts))

        logger.info(
            f"Game {len(detected_games)}: [{game_start_ts:.0f}s - {game_end_ts:.0f}s] "
            f"({duration:.0f}s) result={anchor_result} "
            f"gameplay_frames={gameplay_count}"
            f"{' NEEDS_REVIEW' if needs_review else ''}"
        )

    # ── Orphan gameplay stretches ──
    _find_orphan_games(sorted_cls, used_ranges, detected_games, video_duration)

    detected_games.sort(key=lambda g: g["start_ts"])
    logger.info(f"Game assembly complete: {len(detected_games)} games")
    return detected_games


def _find_orphan_games(
    sorted_cls: List[Dict],
    used_ranges: List[Tuple[float, float]],
    detected_games: List[Dict],
    video_duration: float,
):
    """Find long gameplay stretches not covered by any result-anchored game."""
    def _is_claimed(ts: float) -> bool:
        for start, end in used_ranges:
            if start - 30 <= ts <= end + 30:
                return True
        return False

    # Runs hold gameplay frames only. A short break of mid-match screens
    # (side-swap hero select, round transition, spawn room) between gameplay
    # frames does not end a run: it is the same match.
    gameplay_runs: List[List[Dict]] = []
    current_run: List[Dict] = []

    def _close_run():
        nonlocal current_run
        if len(current_run) >= 3:
            gameplay_runs.append(current_run)
        current_run = []

    for c in sorted_cls:
        ts = c["timestamp"]
        claimed = _is_claimed(ts)
        within_gap = bool(current_run) and ts - current_run[-1]["timestamp"] <= ORPHAN_MAX_BRIDGE_GAP
        if c["state"] == GAMEPLAY_STATE and not claimed:
            if current_run and not within_gap:
                _close_run()
            current_run.append(c)
        elif c["state"] in ORPHAN_BRIDGE_STATES and not claimed and within_gap:
            continue
        else:
            _close_run()
    _close_run()

    for run in gameplay_runs:
        run_start = run[0]["timestamp"]
        run_end = run[-1]["timestamp"]
        duration = run_end - run_start

        if duration < MIN_GAME_DURATION:
            continue

        # Look for hero_select just before
        start_ts = run_start
        for c in sorted_cls:
            if c["state"] == "hero_select" and run_start - 60 < c["timestamp"] < run_start:
                start_ts = c["timestamp"]
                break

        end_ts = min(run_end + 10.0, start_ts + MAX_GAME_DURATION)

        detected_games.append({
            "start_ts": start_ts,
            "end_ts": end_ts,
            "game_result": None,
            "hero": None,
            "map_name": None,
            "needs_review": True,
            "review_reason": "no_result",
            "gameplay_frames": len(run),
        })
        used_ranges.append((start_ts, end_ts))

        logger.info(
            f"Orphan game: [{start_ts:.0f}s - {end_ts:.0f}s] [NEEDS REVIEW]"
        )
