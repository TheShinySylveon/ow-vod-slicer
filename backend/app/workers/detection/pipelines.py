"""Main detection pipeline orchestrators: claude_direct, scene_change, and dispatcher."""

import logging
import os
import tempfile
import time as _time
from typing import Dict, List, Optional

from app.config import settings
from app.services.progress import update_progress
from app.services.storage_factory import get_storage
from app.workers.detection.assembly import build_games_from_classifications
from app.workers.detection.calibration import (
    apply_correction_calibration,
    get_adaptive_split_threshold,
    load_correction_stats,
)
from app.workers.detection.classify import (
    cache_classifications,
    classify_frames_with_claude,
    classify_two_pass,
    clear_classification_cache,
)
from app.workers.detection.constants import (
    COARSE_INTERVAL,
    DENSE_INTERVAL,
    EXTRACTION_FPS,
    EXTRACTION_WIDTH,
    SCENE_CHANGE_THRESHOLD,
)
from app.workers.detection.frames import (
    detect_scene_changes,
    extract_frames_at_interval,
    extract_frames_ffmpeg,
    prefilter_result_frames,
)
from app.workers.detection.refinement import (
    extend_game_ends,
    refine_boundaries_dense,
    split_long_games,
)

logger = logging.getLogger(__name__)


def detect_claude_direct(video_path: str, job_id: Optional[str] = None) -> List[Dict]:
    """Claude-direct detection: uniform sampling -> Claude -> anchor assembly -> refine.

    This is the accuracy-first pipeline. Every N seconds, we extract a frame
    and ask Claude what's on screen. No histogram heuristics involved.
    """
    logger.info(f"=== CLAUDE-DIRECT detection mode ===")
    logger.info(f"Coarse interval: {COARSE_INTERVAL}s, Dense interval: {DENSE_INTERVAL}s")
    total_start = _time.monotonic()

    # Clear classification cache from any previous run for this job
    if job_id:
        clear_classification_cache(job_id)

    # Load correction stats from past user reviews
    correction_stats = load_correction_stats()
    if correction_stats.get("total_corrections", 0) > 0:
        logger.info(f"Loaded {correction_stats['total_corrections']} past corrections for calibration")

    # Use adaptive split threshold based on correction history
    split_threshold = get_adaptive_split_threshold(correction_stats)

    with tempfile.TemporaryDirectory(prefix="detect_direct_") as work_dir:
        # ── Phase 1: Extract frames ──
        # Adaptive coarse interval: scale up for very long VODs to cap API cost.
        # For VODs over 6 hours, increase the interval proportionally.
        # Victory/defeat screens are visible for ~5s, so 15s is still safe.
        adaptive_interval = COARSE_INTERVAL
        # First extract to get duration, then potentially re-extract with adapted interval
        if job_id:
            update_progress(job_id, "extracting", "Extracting frames from VOD",
                            detail=f"Sampling 1 frame every {adaptive_interval:.0f} seconds...")

        coarse_dir = os.path.join(work_dir, "coarse")
        os.makedirs(coarse_dir)

        frames, video_duration = extract_frames_at_interval(
            video_path, coarse_dir,
            interval=adaptive_interval,
            width=EXTRACTION_WIDTH,
        )

        if not frames:
            raise ValueError("No frames extracted from video")

        # Adapt interval for very long VODs and re-extract if needed
        if video_duration > 21600:  # 6 hours
            scale = min(video_duration / 21600, 2.0)  # cap at 2x
            new_interval = round(COARSE_INTERVAL * scale, 1)
            if new_interval > adaptive_interval:
                adaptive_interval = new_interval
                logger.info(
                    f"VOD is {video_duration/3600:.1f}h — adapting coarse interval "
                    f"from {COARSE_INTERVAL}s to {adaptive_interval}s"
                )
                # Subsample existing frames instead of re-extracting
                step = max(1, round(adaptive_interval / COARSE_INTERVAL))
                frames = frames[::step]
                logger.info(f"Subsampled to {len(frames)} frames (every {step}th frame)")

        logger.info(
            f"Coarse pass: {len(frames)} frames over {video_duration:.0f}s "
            f"({video_duration/3600:.1f}h)"
        )

        # ── Phase 1b: Pixel-based result pre-filter ──
        result_hints = prefilter_result_frames(frames)
        if result_hints:
            hint_summary = {}
            for hint in result_hints.values():
                hint_summary[hint] = hint_summary.get(hint, 0) + 1
            logger.info(f"Pixel pre-filter: {len(result_hints)} result hints — {hint_summary}")

        # Build context hint from pre-filter results
        prefilter_context = ""
        if result_hints:
            hint_lines = []
            for ts, hint in sorted(result_hints.items()):
                hint_type = "VICTORY" if "victory" in hint else "DEFEAT"
                hint_lines.append(f"  t={ts:.0f}s: pixel analysis suggests {hint_type}")
            prefilter_context = (
                "\n\nPIXEL PRE-FILTER HINTS (for cross-validation):\n"
                + "\n".join(hint_lines[:20])  # Cap to avoid bloating prompt
                + "\nUse these hints to double-check your classifications at these timestamps."
            )

        # ── Phase 2: Classify all coarse frames ──
        # Use two-pass (Haiku triage + Sonnet refinement) for the coarse pass
        # to reduce API cost. Boundary refinement (Phase 5) always uses Sonnet.
        classifications = classify_two_pass(
            frames, job_id=job_id,
            context_hint=prefilter_context,
        )

        # Cache classifications for potential re-detection later
        if job_id and classifications:
            cache_classifications(job_id, classifications)

        # ── Phase 3: Anchor-based game assembly ──
        if job_id:
            update_progress(job_id, "assembling", "Assembling games from classifications",
                            detail="Finding victory/defeat anchors and building game boundaries...")
        games = build_games_from_classifications(classifications, video_duration)
        logger.info(f"Coarse pass found {len(games)} games")

        # ── Phase 4: Split long games ──
        if games:
            long_count = sum(1 for g in games if (g["end_ts"] - g["start_ts"]) >= split_threshold)
            if long_count > 0:
                if job_id:
                    update_progress(job_id, "refining", "Scanning long games for splits",
                                    current=0, total=long_count,
                                    detail=f"Found {long_count} games over {split_threshold/60:.0f}min — checking for missed boundaries...")
                games = split_long_games(video_path, games, work_dir, job_id=job_id,
                                         threshold=split_threshold, video_duration=video_duration)

        # ── Phase 5: Dense boundary refinement ──
        if games:
            if job_id:
                update_progress(job_id, "refining", "Refining game boundaries",
                                current=0, total=len(games),
                                detail=f"Dense-sampling around {len(games)} game boundaries...")
            games = refine_boundaries_dense(video_path, games, work_dir, job_id=job_id,
                                             video_duration=video_duration)

        # ── Phase 6: Extend game ends to include post-game ──
        if games:
            games = extend_game_ends(video_path, games, work_dir, video_duration=video_duration)

        # ── Phase 7: Apply learned calibration from past corrections ──
        if games and correction_stats.get("total_corrections", 0) >= 5:
            games = apply_correction_calibration(games, correction_stats)

        # Clean up gameplay_frames key (internal use only)
        for g in games:
            g.pop("gameplay_frames", None)

        # Clean up preview frames from storage
        if job_id:
            try:
                storage = get_storage()
                prefix = f"detection/frames/{job_id}/"
                preview_files = storage.list_files(prefix)
                for f in preview_files:
                    try:
                        storage.delete_file(f)
                    except Exception:
                        pass
                if preview_files:
                    logger.debug(f"Cleaned up {len(preview_files)} preview frames")
            except Exception as e:
                logger.debug(f"Preview frame cleanup failed: {e}")

        if job_id:
            update_progress(job_id, "complete", "Detection complete",
                            current=len(games), total=len(games),
                            detail=f"Found {len(games)} games")

        total_elapsed = _time.monotonic() - total_start
        logger.info(
            f"Claude-direct pipeline complete in {total_elapsed/60:.1f} minutes: "
            f"{len(games)} games"
        )

        return games


def detect_scene_change(video_path: str, job_id: Optional[str] = None) -> List[Dict]:
    """Scene-change detection: histogram -> Claude -> anchor assembly -> refine."""
    logger.info(f"=== SCENE-CHANGE detection mode ===")
    total_start = _time.monotonic()

    correction_stats = load_correction_stats()
    split_threshold = get_adaptive_split_threshold(correction_stats)

    with tempfile.TemporaryDirectory(prefix="detect_sc_") as work_dir:
        if job_id:
            update_progress(job_id, "extracting", "Extracting frames from VOD",
                            detail="Extracting at 2fps for scene analysis...")

        total_frames, video_duration = extract_frames_ffmpeg(
            video_path, work_dir, fps=EXTRACTION_FPS, width=EXTRACTION_WIDTH
        )

        if total_frames == 0:
            raise ValueError("No frames extracted from video")

        logger.info(f"Video: {video_duration:.0f}s ({video_duration/3600:.1f}h)")

        if job_id:
            update_progress(job_id, "scene_detect", "Scanning for scene changes",
                            detail=f"Analyzing {total_frames} frames...")

        transitions = detect_scene_changes(
            work_dir, total_frames, EXTRACTION_FPS,
            threshold=SCENE_CHANGE_THRESHOLD,
        )

        if not transitions:
            logger.warning("No scene changes — trying relaxed threshold")
            transitions = detect_scene_changes(
                work_dir, total_frames, EXTRACTION_FPS,
                threshold=SCENE_CHANGE_THRESHOLD + 0.2,
            )

        if not transitions:
            logger.error("No scene changes found")
            return []

        classifications = classify_frames_with_claude(
            transitions, job_id=job_id,
            progress_phase="classifying",
            progress_label="Classifying transitions with AI",
        )

        if job_id:
            update_progress(job_id, "assembling", "Assembling games",
                            detail="Building game boundaries from classifications...")
        games = build_games_from_classifications(classifications, video_duration)

        # Split long games
        if games:
            games = split_long_games(video_path, games, work_dir, job_id=job_id,
                                     threshold=split_threshold, video_duration=video_duration)

        if games:
            if job_id:
                update_progress(job_id, "refining", "Refining game boundaries",
                                current=0, total=len(games))
            games = refine_boundaries_dense(video_path, games, work_dir, job_id=job_id,
                                             video_duration=video_duration)

        # Extend game ends
        if games:
            games = extend_game_ends(video_path, games, work_dir, video_duration=video_duration)

        # Apply learned calibration
        if games and correction_stats.get("total_corrections", 0) >= 5:
            games = apply_correction_calibration(games, correction_stats)

        for g in games:
            g.pop("gameplay_frames", None)

        # Clean up preview frames from storage
        if job_id:
            try:
                storage = get_storage()
                prefix = f"detection/frames/{job_id}/"
                preview_files = storage.list_files(prefix)
                for f in preview_files:
                    try:
                        storage.delete_file(f)
                    except Exception:
                        pass
                if preview_files:
                    logger.debug(f"Cleaned up {len(preview_files)} preview frames")
            except Exception as e:
                logger.debug(f"Preview frame cleanup failed: {e}")

        if job_id:
            update_progress(job_id, "complete", "Detection complete",
                            current=len(games), total=len(games),
                            detail=f"Found {len(games)} games")

        total_elapsed = _time.monotonic() - total_start
        logger.info(
            f"Scene-change pipeline complete in {total_elapsed/60:.1f} minutes: "
            f"{len(games)} games from {len(transitions)} transitions"
        )

        return games


def detect_game_states(
    video_path: str,
    fps: float = EXTRACTION_FPS,
    confidence_threshold: float = SCENE_CHANGE_THRESHOLD,
    job_id: Optional[str] = None,
) -> List[Dict]:
    """Main entry point — dispatches to the configured detection mode."""
    mode = settings.DETECTION_MODE
    logger.info(f"Detection mode: {mode}")

    if mode == "claude_direct":
        return detect_claude_direct(video_path, job_id=job_id)
    elif mode == "scene_change":
        return detect_scene_change(video_path, job_id=job_id)
    else:
        logger.warning(f"Unknown DETECTION_MODE '{mode}', falling back to claude_direct")
        return detect_claude_direct(video_path, job_id=job_id)
