"""Analytics endpoints for detection accuracy, game stats, and upload metrics."""

from fastapi import APIRouter, Depends
from sqlalchemy import select, func, case
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Job, Clip, JobStatus, ClipStatus, BoundaryCorrection, ClassificationFeedback
from app.auth import verify_auth

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/overview", dependencies=[Depends(verify_auth)])
async def get_overview(db: AsyncSession = Depends(get_db)):
    """Aggregate stats: jobs by status, clips done vs error, YouTube uploads."""

    # Jobs
    total_jobs_q = await db.execute(select(func.count(Job.id)))
    total_jobs = total_jobs_q.scalar() or 0

    jobs_by_status_q = await db.execute(
        select(Job.status, func.count(Job.id)).group_by(Job.status)
    )
    jobs_by_status = {row[0].value if hasattr(row[0], "value") else str(row[0]): row[1] for row in jobs_by_status_q.all()}

    # Clips
    total_clips_q = await db.execute(select(func.count(Clip.id)))
    total_clips = total_clips_q.scalar() or 0

    clips_done_q = await db.execute(
        select(func.count(Clip.id)).where(Clip.status == ClipStatus.DONE)
    )
    clips_done = clips_done_q.scalar() or 0

    clips_error_q = await db.execute(
        select(func.count(Clip.id)).where(Clip.status == ClipStatus.ERROR)
    )
    clips_error = clips_error_q.scalar() or 0

    # YouTube uploads
    yt_uploads_q = await db.execute(
        select(func.count(Clip.id)).where(Clip.youtube_video_id.isnot(None))
    )
    youtube_uploads = yt_uploads_q.scalar() or 0

    return {
        "total_jobs": total_jobs,
        "jobs_by_status": jobs_by_status,
        "total_clips": total_clips,
        "clips_done": clips_done,
        "clips_error": clips_error,
        "youtube_uploads": youtube_uploads,
    }


@router.get("/detection", dependencies=[Depends(verify_auth)])
async def get_detection_stats(db: AsyncSession = Depends(get_db)):
    """Detection quality: boundary corrections and classification feedback.

    Includes all corrections — both active (job exists) and orphaned
    (job deleted, corrections preserved for learning).
    """

    # Total boundary corrections
    total_corrections_q = await db.execute(select(func.count(BoundaryCorrection.id)))
    total_corrections = total_corrections_q.scalar() or 0

    # Average deltas
    avg_deltas_q = await db.execute(
        select(
            func.avg(BoundaryCorrection.start_delta),
            func.avg(BoundaryCorrection.end_delta),
        )
    )
    avg_row = avg_deltas_q.one()
    avg_start_delta = round(avg_row[0], 2) if avg_row[0] is not None else None
    avg_end_delta = round(avg_row[1], 2) if avg_row[1] is not None else None

    # Correction type distribution
    correction_types_q = await db.execute(
        select(BoundaryCorrection.correction_type, func.count(BoundaryCorrection.id))
        .group_by(BoundaryCorrection.correction_type)
    )
    correction_types = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in correction_types_q.all()
    }

    # Total classification feedback
    total_feedback_q = await db.execute(select(func.count(ClassificationFeedback.id)))
    total_feedback = total_feedback_q.scalar() or 0

    # Top misclassification pairs (predicted -> corrected)
    misclass_q = await db.execute(
        select(
            ClassificationFeedback.predicted_state,
            ClassificationFeedback.corrected_state,
            func.count(ClassificationFeedback.id),
        )
        .where(
            ClassificationFeedback.predicted_state.isnot(None),
            ClassificationFeedback.corrected_state.isnot(None),
        )
        .group_by(ClassificationFeedback.predicted_state, ClassificationFeedback.corrected_state)
        .order_by(func.count(ClassificationFeedback.id).desc())
        .limit(10)
    )
    top_misclassifications = [
        {"predicted": row[0], "corrected": row[1], "count": row[2]}
        for row in misclass_q.all()
    ]

    # Confidence vs correction rate: how often each confidence level gets corrected
    confidence_q = await db.execute(
        select(
            ClassificationFeedback.predicted_confidence,
            func.count(ClassificationFeedback.id),
        )
        .where(ClassificationFeedback.predicted_confidence.isnot(None))
        .group_by(ClassificationFeedback.predicted_confidence)
    )
    confidence_breakdown = {
        row[0]: row[1] for row in confidence_q.all()
    }

    return {
        "total_corrections": total_corrections,
        "avg_start_delta": avg_start_delta,
        "avg_end_delta": avg_end_delta,
        "correction_types": correction_types,
        "total_feedback": total_feedback,
        "top_misclassifications": top_misclassifications,
        "corrections_by_confidence": confidence_breakdown,
    }


@router.get("/games", dependencies=[Depends(verify_auth)])
async def get_game_stats(db: AsyncSession = Depends(get_db)):
    """Game statistics: hero/map distribution, win rates, avg duration."""

    # Hero distribution
    hero_q = await db.execute(
        select(Clip.hero, func.count(Clip.id))
        .where(Clip.hero.isnot(None))
        .group_by(Clip.hero)
        .order_by(func.count(Clip.id).desc())
    )
    heroes = [{"hero": row[0], "count": row[1]} for row in hero_q.all()]

    # Map distribution
    map_q = await db.execute(
        select(Clip.map_name, func.count(Clip.id))
        .where(Clip.map_name.isnot(None))
        .group_by(Clip.map_name)
        .order_by(func.count(Clip.id).desc())
    )
    maps = [{"map": row[0], "count": row[1]} for row in map_q.all()]

    # Win/loss/draw rates
    result_q = await db.execute(
        select(Clip.game_result, func.count(Clip.id))
        .where(Clip.game_result.isnot(None))
        .group_by(Clip.game_result)
    )
    results = {row[0]: row[1] for row in result_q.all()}

    # Average clip duration
    avg_duration_q = await db.execute(
        select(func.avg(Clip.end_ts - Clip.start_ts))
        .where(Clip.status == ClipStatus.DONE)
    )
    avg_duration = avg_duration_q.scalar()
    avg_duration = round(avg_duration, 1) if avg_duration is not None else None

    return {
        "heroes": heroes,
        "maps": maps,
        "results": results,
        "avg_duration_seconds": avg_duration,
    }


@router.get("/youtube", dependencies=[Depends(verify_auth)])
async def get_youtube_stats(db: AsyncSession = Depends(get_db)):
    """YouTube upload stats: total, successful, failed, by status."""

    # Total with any youtube_upload_status set
    total_q = await db.execute(
        select(func.count(Clip.id)).where(Clip.youtube_upload_status.isnot(None))
    )
    total = total_q.scalar() or 0

    # Successful (youtube_video_id is set)
    successful_q = await db.execute(
        select(func.count(Clip.id)).where(Clip.youtube_video_id.isnot(None))
    )
    successful = successful_q.scalar() or 0

    # Failed
    failed_q = await db.execute(
        select(func.count(Clip.id)).where(Clip.youtube_upload_status == "error")
    )
    failed = failed_q.scalar() or 0

    # By status
    by_status_q = await db.execute(
        select(Clip.youtube_upload_status, func.count(Clip.id))
        .where(Clip.youtube_upload_status.isnot(None))
        .group_by(Clip.youtube_upload_status)
    )
    by_status = {row[0]: row[1] for row in by_status_q.all()}

    return {
        "total": total,
        "successful": successful,
        "failed": failed,
        "by_status": by_status,
    }
