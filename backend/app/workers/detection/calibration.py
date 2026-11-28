"""Boundary correction stats, calibration, and adaptive thresholds."""

import logging
from datetime import datetime, timezone
from typing import Dict, List

from sqlalchemy import func

from app.config import settings
from app.workers.sync_db import get_sync_db
from app.workers.detection.constants import (
    MIN_GAME_DURATION,
    SPLIT_SCAN_THRESHOLD,
)

logger = logging.getLogger(__name__)

# ── Feedback decay ──────────────────────────────────────────────────
# Corrections older than DECAY_HORIZON days are down-weighted.
# Recent corrections (within FRESH_WINDOW days) get full weight.
DECAY_HORIZON_DAYS = settings.FEEDBACK_DECAY_HORIZON_DAYS
FRESH_WINDOW_DAYS = settings.FEEDBACK_FRESH_WINDOW_DAYS


def load_correction_stats() -> Dict:
    """Load aggregated statistics from past boundary corrections.

    Applies time-based decay so recent corrections carry more weight
    than stale ones. Corrections survive job deletion (job_id may be NULL).

    Returns a dict with calibration data the pipeline uses to tune
    detection parameters:

      {
        "total_corrections": int,
        "avg_start_delta": float,    # How much we tend to be off on starts
        "avg_end_delta": float,      # How much we tend to be off on ends
        "avg_game_duration": float,  # What real game durations look like
        "split_rate": float,         # % of games that needed splitting
        "false_positive_rate": float, # % of detected games that were removed
        "missed_game_rate": float,    # How many games users had to add
      }
    """
    try:
        from app.models import BoundaryCorrection, CorrectionType

        with get_sync_db() as session:
            # Count by correction type (all corrections, including orphaned ones)
            type_counts = dict(
                session.query(
                    BoundaryCorrection.correction_type,
                    func.count(BoundaryCorrection.id),
                ).group_by(BoundaryCorrection.correction_type).all()
            )

            total = sum(type_counts.values())
            if total == 0:
                return {"total_corrections": 0}

            # Time-decay weighted boundary deltas from BOUNDARY_ADJUSTED corrections.
            # Recent corrections get weight 1.0, old corrections decay toward 0.5.
            # Computed in Python to avoid SQLite/PostgreSQL date-function incompatibility.
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            decay_span = max((DECAY_HORIZON_DAYS - FRESH_WINDOW_DAYS), 1)

            boundary_rows = session.query(
                BoundaryCorrection.start_delta,
                BoundaryCorrection.end_delta,
                BoundaryCorrection.duration_delta,
                BoundaryCorrection.created_at,
            ).filter(
                BoundaryCorrection.correction_type == CorrectionType.BOUNDARY_ADJUSTED,
                BoundaryCorrection.start_delta.isnot(None),
            ).all()

            def _decay_weight(created_at: datetime) -> float:
                """1.0 for fresh, 0.5 for stale, linear interpolation between."""
                age_days = (now - created_at).total_seconds() / 86400
                if age_days <= FRESH_WINDOW_DAYS:
                    return 1.0
                if age_days >= DECAY_HORIZON_DAYS:
                    return 0.5
                return 1.0 - 0.5 * (age_days - FRESH_WINDOW_DAYS) / decay_span

            w_start, w_end, w_dur, w_total = 0.0, 0.0, 0.0, 0.0
            for row in boundary_rows:
                w = _decay_weight(row.created_at)
                w_start += (row.start_delta or 0) * w
                w_end += (row.end_delta or 0) * w
                w_dur += (row.duration_delta or 0) * w
                w_total += w

            boundary_count = len(boundary_rows)
            avg_start = (w_start / w_total) if w_total else 0
            avg_end = (w_end / w_total) if w_total else 0
            avg_dur_delta = (w_dur / w_total) if w_total else 0

            # Average corrected game duration (from adjusted + added games)
            avg_duration = session.query(
                func.avg(
                    BoundaryCorrection.corrected_end_ts - BoundaryCorrection.corrected_start_ts
                )
            ).filter(
                BoundaryCorrection.corrected_start_ts.isnot(None),
                BoundaryCorrection.corrected_end_ts.isnot(None),
            ).scalar()

            # Total unique jobs that have had any corrections (excluding orphaned)
            total_jobs = session.query(
                func.count(func.distinct(BoundaryCorrection.job_id))
            ).filter(
                BoundaryCorrection.job_id.isnot(None),
            ).scalar() or 1

            stats = {
                "total_corrections": total,
                "total_jobs": total_jobs,
                "avg_start_delta": round(avg_start, 1),
                "avg_end_delta": round(avg_end, 1),
                "avg_duration_delta": round(avg_dur_delta, 1),
                "boundary_adjustments": boundary_count,
                "games_split": type_counts.get(CorrectionType.GAME_SPLIT, 0),
                "games_removed": type_counts.get(CorrectionType.GAME_REMOVED, 0),
                "games_added": type_counts.get(CorrectionType.GAME_ADDED, 0),
                "results_corrected": type_counts.get(CorrectionType.RESULT_CORRECTED, 0),
                "avg_game_duration": round(avg_duration, 1) if avg_duration else None,
            }

            logger.info(f"Loaded correction stats: {stats}")
            return stats

    except Exception as e:
        logger.warning(f"Failed to load correction stats: {e}")
        return {"total_corrections": 0}


def apply_correction_calibration(games: List[Dict], stats: Dict) -> List[Dict]:
    """Apply learned calibration from past corrections to detected games.

    Uses aggregate statistics from user corrections to:
    1. Adjust game start/end timestamps by the average user correction delta
    2. Lower the split scan threshold if users frequently split games
    3. Flag games whose duration deviates from the learned average
    """
    if stats.get("total_corrections", 0) < 5:
        return games

    calibrated = []
    avg_start_delta = stats.get("avg_start_delta", 0)
    avg_end_delta = stats.get("avg_end_delta", 0)
    avg_game_dur = stats.get("avg_game_duration")
    boundary_adjustments = stats.get("boundary_adjustments", 0)

    for game in games:
        g = dict(game)

        # Apply systematic offset correction if we have enough boundary data
        if boundary_adjustments >= 10:
            if abs(avg_start_delta) > 3:
                g["start_ts"] = max(0, g["start_ts"] + avg_start_delta)
                logger.debug(
                    f"Calibrated start: {game['start_ts']:.0f}s → {g['start_ts']:.0f}s "
                    f"(avg user correction: {avg_start_delta:+.1f}s)"
                )
            if abs(avg_end_delta) > 3:
                g["end_ts"] = g["end_ts"] + avg_end_delta

        # Flag games with unusual duration based on learned average
        if avg_game_dur and avg_game_dur > 0:
            duration = g["end_ts"] - g["start_ts"]
            if duration > avg_game_dur * 2.0:
                g["needs_review"] = True
                logger.info(
                    f"Flagging game [{g['start_ts']:.0f}s-{g['end_ts']:.0f}s] "
                    f"({duration:.0f}s) — over 2x learned avg ({avg_game_dur:.0f}s)"
                )

        calibrated.append(g)

    return calibrated


def get_adaptive_split_threshold(stats: Dict) -> float:
    """Compute the split scan threshold based on correction history.

    If users frequently split games, lower the threshold so the detector
    catches them automatically next time.
    """
    base_threshold = SPLIT_SCAN_THRESHOLD

    if stats.get("total_corrections", 0) < 3:
        return base_threshold

    # If we know the average real game duration, use 1.5x that as threshold
    avg_dur = stats.get("avg_game_duration")
    if avg_dur and avg_dur > MIN_GAME_DURATION:
        learned_threshold = avg_dur * 1.5
        learned_threshold = max(300, min(learned_threshold, base_threshold))
        logger.info(
            f"Adaptive split threshold: {learned_threshold:.0f}s "
            f"(based on avg game duration {avg_dur:.0f}s)"
        )
        return learned_threshold

    # If many games were split, lower the threshold
    split_count = stats.get("games_split", 0)
    total_jobs = stats.get("total_jobs", 1)
    if split_count > 0 and split_count / total_jobs > 0.3:
        lowered = base_threshold * 0.7
        logger.info(
            f"Adaptive split threshold: {lowered:.0f}s "
            f"(high split rate: {split_count}/{total_jobs} jobs)"
        )
        return lowered

    return base_threshold
