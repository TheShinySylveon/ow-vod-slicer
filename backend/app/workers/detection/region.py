"""Region-based re-detection: re-run the detection pipeline on a specific time range.

When a user corrects boundaries, this allows re-detecting only the affected
region instead of the full VOD. Extracts frames within the region, classifies
them, assembles games, and refines boundaries -- all scoped to the time range.
"""

import logging
import os
import tempfile
from typing import Dict, List, Optional

from app.config import settings
from app.services.progress import update_progress
from app.workers.detection.assembly import build_games_from_classifications
from app.workers.detection.calibration import (
    apply_correction_calibration,
    get_adaptive_split_threshold,
    load_correction_stats,
)
from app.workers.detection.classify import (
    classify_frames_with_claude,
    get_cached_classifications,
    cache_classifications,
)
from app.workers.detection.constants import (
    COARSE_INTERVAL,
    DENSE_INTERVAL,
    EXTRACTION_WIDTH,
)
from app.workers.detection.frames import extract_frames_at_interval
from app.workers.detection.refinement import (
    extend_game_ends,
    refine_boundaries_dense,
    split_long_games,
)

logger = logging.getLogger(__name__)


def redetect_region(
    video_path: str,
    start_time: float,
    end_time: float,
    video_duration: float,
    job_id: Optional[str] = None,
    padding: float = 60.0,
) -> List[Dict]:
    """Re-detect games within a specific time region of the VOD.

    This runs a focused version of the full detection pipeline, constrained
    to [start_time - padding, end_time + padding]. Useful when the user
    has corrected boundaries and wants to re-detect only the affected area.

    Args:
        video_path: Path to the VOD file.
        start_time: Start of the region to re-detect (seconds).
        end_time: End of the region to re-detect (seconds).
        video_duration: Total VOD duration (seconds).
        job_id: Optional job ID for progress reporting.
        padding: Extra time (seconds) around the region to include for
            context. Prevents cutting off games that span the region boundary.

    Returns:
        List of detected game dicts with start_ts, end_ts, game_result, etc.
    """
    # Expand region with padding, clamped to video bounds
    region_start = max(0, start_time - padding)
    region_end = min(video_duration, end_time + padding)
    region_duration = region_end - region_start

    logger.info(
        f"=== Region re-detection: [{region_start:.0f}s - {region_end:.0f}s] "
        f"({region_duration:.0f}s, padding={padding:.0f}s) ==="
    )

    if region_duration < 30:
        logger.warning("Region too short for meaningful detection")
        return []

    correction_stats = load_correction_stats()
    split_threshold = get_adaptive_split_threshold(correction_stats)

    # Use a denser sampling interval for region re-detection since
    # we're dealing with a much smaller time range. Half the coarse
    # interval provides better resolution without excessive cost.
    region_interval = max(DENSE_INTERVAL, COARSE_INTERVAL / 2)

    with tempfile.TemporaryDirectory(prefix="redetect_region_") as work_dir:
        # ── Phase 1: Extract frames in the region ──
        if job_id:
            update_progress(
                job_id, "redetecting", "Re-detecting region",
                detail=f"Extracting frames from {region_start:.0f}s to {region_end:.0f}s...",
            )

        frames_dir = os.path.join(work_dir, "region_frames")
        os.makedirs(frames_dir)

        frames, _ = extract_frames_at_interval(
            video_path,
            frames_dir,
            interval=region_interval,
            width=EXTRACTION_WIDTH,
            start_time=region_start,
            end_time=region_end,
            video_duration=video_duration,
        )

        if not frames:
            logger.warning("No frames extracted in region")
            return []

        logger.info(
            f"Region extraction: {len(frames)} frames at {region_interval:.0f}s intervals"
        )

        # ── Phase 2: Classify frames (with cache support) ──
        # Check cache for frames already classified in the initial detection
        all_timestamps = [f[1] for f in frames]
        cached_results = []
        uncached_frames = frames

        if job_id:
            cached_results, uncached_ts = get_cached_classifications(job_id, all_timestamps)
            if cached_results:
                uncached_ts_set = set(uncached_ts)
                uncached_frames = [f for f in frames if f[1] in uncached_ts_set]
                logger.info(
                    f"Cache hit: {len(cached_results)} frames cached, "
                    f"{len(uncached_frames)} need classification"
                )

        if uncached_frames:
            new_classifications = classify_frames_with_claude(
                uncached_frames,
                job_id=job_id,
                progress_phase="redetecting",
                progress_label="Classifying region frames with AI",
                context_hint=(
                    f"These frames are from a specific region ({region_start:.0f}s - {region_end:.0f}s) "
                    f"of a longer VOD. Focus on identifying game boundaries within this section."
                ),
            )
            # Cache the new results
            if job_id and new_classifications:
                cache_classifications(job_id, new_classifications)
            classifications = cached_results + (new_classifications or [])
        else:
            classifications = cached_results

        if not classifications:
            logger.warning("No classifications returned for region")
            return []

        # ── Phase 3: Assemble games ──
        if job_id:
            update_progress(
                job_id, "redetecting", "Assembling games from region",
                detail="Finding game boundaries in re-detected region...",
            )

        # For assembly, we use region_end as the "video_duration" context
        # since the classifications are scoped to this region
        games = build_games_from_classifications(classifications, region_end)
        logger.info(f"Region assembly found {len(games)} games")

        # ── Phase 4: Split long games ──
        if games:
            long_count = sum(
                1 for g in games if (g["end_ts"] - g["start_ts"]) >= split_threshold
            )
            if long_count > 0:
                games = split_long_games(
                    video_path, games, work_dir,
                    job_id=job_id,
                    threshold=split_threshold,
                    video_duration=video_duration,
                )

        # ── Phase 5: Dense boundary refinement ──
        if games:
            if job_id:
                update_progress(
                    job_id, "redetecting", "Refining region boundaries",
                    current=0, total=len(games),
                    detail=f"Dense-sampling around {len(games)} game boundaries...",
                )
            games = refine_boundaries_dense(
                video_path, games, work_dir,
                job_id=job_id,
                video_duration=video_duration,
            )

        # ── Phase 6: Extend game ends ──
        if games:
            games = extend_game_ends(
                video_path, games, work_dir,
                video_duration=video_duration,
            )

        # ── Phase 7: Apply calibration ──
        if games and correction_stats.get("total_corrections", 0) >= 5:
            games = apply_correction_calibration(games, correction_stats)

        # Clean up internal keys
        for g in games:
            g.pop("gameplay_frames", None)

        if job_id:
            update_progress(
                job_id, "redetecting", "Region re-detection complete",
                current=len(games), total=len(games),
                detail=f"Found {len(games)} games in region",
            )

        logger.info(
            f"Region re-detection complete: {len(games)} games "
            f"in [{region_start:.0f}s - {region_end:.0f}s]"
        )

        return games
