"""API endpoints for classification feedback / corrections.

Users flag misclassified frames during the Review workflow.
Accumulated corrections are injected into the Claude prompt as
few-shot examples on future detection runs.
"""

import logging
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import ClassificationFeedback, BoundaryCorrection, CorrectionType, Job
from app.schemas import FeedbackCreate, FeedbackResponse, FeedbackListResponse
from app.auth import verify_auth

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/feedback", tags=["feedback"])


@router.post("", response_model=FeedbackResponse, status_code=201)
async def submit_feedback(
    data: FeedbackCreate,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> FeedbackResponse:
    """Submit a classification correction.

    When a user spots a misclassification during review (e.g., a replay
    screen classified as gameplay), they submit a correction here.
    """
    # Validate the job exists
    result = await db.execute(select(Job).where(Job.id == data.job_id))
    job = result.scalars().first()
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {data.job_id} not found")

    feedback = ClassificationFeedback(
        job_id=data.job_id,
        clip_id=data.clip_id,
        feedback_type=data.feedback_type,
        timestamp=data.timestamp,
        predicted_state=data.predicted_state,
        corrected_state=data.corrected_state,
        predicted_confidence=data.predicted_confidence,
        merge_target_index=data.merge_target_index,
        notes=data.notes,
    )
    db.add(feedback)
    await db.commit()
    await db.refresh(feedback)

    if data.feedback_type == "game_fragment":
        logger.info(
            f"Fragment feedback: clip is part of game {data.merge_target_index} "
            f"at {data.timestamp:.0f}s (job {data.job_id})"
        )
    else:
        logger.info(
            f"Feedback submitted: {data.predicted_state}→{data.corrected_state} "
            f"at {data.timestamp:.0f}s (job {data.job_id})"
        )

    return FeedbackResponse.model_validate(feedback)


@router.get("", response_model=FeedbackListResponse)
async def list_feedback(
    job_id: Optional[UUID] = Query(None, description="Filter by job ID"),
    limit: int = Query(100, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> FeedbackListResponse:
    """List classification feedback with summary statistics."""
    query = select(ClassificationFeedback).order_by(
        ClassificationFeedback.created_at.desc()
    )

    count_query = select(func.count(ClassificationFeedback.id))

    if job_id:
        query = query.where(ClassificationFeedback.job_id == job_id)
        count_query = count_query.where(ClassificationFeedback.job_id == job_id)

    # Get total count
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Get items
    query = query.offset(offset).limit(limit)
    result = await db.execute(query)
    items = result.scalars().all()

    # Build correction summary across ALL matching records (not just current page)
    summary_query = select(
        ClassificationFeedback.predicted_state,
        ClassificationFeedback.corrected_state,
        func.count().label("cnt"),
    ).group_by(
        ClassificationFeedback.predicted_state,
        ClassificationFeedback.corrected_state,
    )
    if job_id:
        summary_query = summary_query.where(ClassificationFeedback.job_id == job_id)
    summary_result = await db.execute(summary_query)
    summary = {
        f"{row.predicted_state}\u2192{row.corrected_state}": row.cnt
        for row in summary_result.all()
        if row.predicted_state and row.corrected_state
    }

    return FeedbackListResponse(
        items=[FeedbackResponse.model_validate(i) for i in items],
        total=total,
        correction_summary=dict(summary),
    )


@router.delete("/{feedback_id}", status_code=204)
async def delete_feedback(
    feedback_id: UUID,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Delete a feedback item."""
    result = await db.execute(
        select(ClassificationFeedback).where(ClassificationFeedback.id == feedback_id)
    )
    feedback = result.scalars().first()
    if not feedback:
        raise HTTPException(status_code=404, detail="Feedback not found")

    from sqlalchemy import delete as sa_delete
    await db.execute(sa_delete(ClassificationFeedback).where(ClassificationFeedback.id == feedback_id))
    await db.commit()


@router.get("/prompt-additions", response_model=dict)
async def get_prompt_additions(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """Get the accumulated feedback formatted for Claude prompt injection.

    Returns the text that should be appended to the classification prompt
    based on all user corrections.
    """
    result = await db.execute(
        select(ClassificationFeedback).order_by(ClassificationFeedback.created_at.desc())
    )
    all_feedback = result.scalars().all()

    if not all_feedback:
        return {"prompt_text": "", "correction_count": 0}

    # Group by correction pattern
    patterns: dict = {}
    for fb in all_feedback:
        key = (fb.predicted_state, fb.corrected_state)
        if key not in patterns:
            patterns[key] = {"count": 0, "notes": []}
        patterns[key]["count"] += 1
        if fb.notes:
            patterns[key]["notes"].append(fb.notes)

    # Build prompt additions
    lines = [
        "",
        "## KNOWN MISCLASSIFICATION PATTERNS (from user corrections):",
        "Pay extra attention to these common mistakes:",
        "",
    ]

    for (predicted, corrected), info in sorted(
        patterns.items(), key=lambda x: -x[1]["count"]
    ):
        lines.append(
            f"- Frames classified as \"{predicted}\" are often actually "
            f"\"{corrected}\" ({info['count']} corrections)."
        )
        # Include up to 3 user notes as guidance
        unique_notes = list(dict.fromkeys(n for n in info["notes"] if n))[:3]
        for note in unique_notes:
            lines.append(f"  Tip: {note}")

    prompt_text = "\n".join(lines)

    return {
        "prompt_text": prompt_text,
        "correction_count": len(all_feedback),
        "patterns": {
            f"{p}→{c}": info["count"]
            for (p, c), info in patterns.items()
        },
    }


@router.get("/correction-stats", response_model=dict)
async def get_correction_stats(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """Get aggregated statistics from boundary corrections.

    Shows what the system has learned from user reviews — how detection
    accuracy has been trending and what calibration is being applied.
    Includes orphaned corrections (job_id NULL) from deleted jobs.
    """
    # Count by type (all corrections, including orphaned)
    type_counts_raw = await db.execute(
        select(BoundaryCorrection.correction_type, func.count(BoundaryCorrection.id))
        .group_by(BoundaryCorrection.correction_type)
    )
    type_counts = {str(row[0].value): row[1] for row in type_counts_raw.all()}

    total = sum(type_counts.values())
    if total == 0:
        return {
            "total_corrections": 0,
            "message": "No corrections yet. Review and adjust game boundaries to help the system learn.",
        }

    # Boundary adjustment averages
    boundary_result = await db.execute(
        select(
            func.avg(BoundaryCorrection.start_delta),
            func.avg(BoundaryCorrection.end_delta),
            func.avg(BoundaryCorrection.duration_delta),
            func.count(BoundaryCorrection.id),
        ).where(
            BoundaryCorrection.correction_type == CorrectionType.BOUNDARY_ADJUSTED
        )
    )
    boundary_row = boundary_result.first()

    # Average corrected game duration
    dur_result = await db.execute(
        select(
            func.avg(BoundaryCorrection.corrected_end_ts - BoundaryCorrection.corrected_start_ts)
        ).where(
            BoundaryCorrection.corrected_start_ts.isnot(None),
            BoundaryCorrection.corrected_end_ts.isnot(None),
        )
    )
    avg_duration = dur_result.scalar()

    # Total unique jobs (excluding orphaned corrections from deleted jobs)
    jobs_result = await db.execute(
        select(func.count(func.distinct(BoundaryCorrection.job_id)))
        .where(BoundaryCorrection.job_id.isnot(None))
    )
    total_jobs = jobs_result.scalar() or 0

    return {
        "total_corrections": total,
        "total_jobs_reviewed": total_jobs,
        "correction_types": type_counts,
        "boundary_calibration": {
            "avg_start_offset": round(boundary_row[0] or 0, 1) if boundary_row else 0,
            "avg_end_offset": round(boundary_row[1] or 0, 1) if boundary_row else 0,
            "avg_duration_change": round(boundary_row[2] or 0, 1) if boundary_row else 0,
            "total_adjustments": boundary_row[3] if boundary_row else 0,
        },
        "learned_avg_game_duration": round(avg_duration, 1) if avg_duration else None,
        "insights": _generate_insights(type_counts, boundary_row, avg_duration, total_jobs),
    }


def _generate_insights(type_counts: dict, boundary_row, avg_duration, total_jobs: int) -> list:
    """Generate human-readable insights from correction data."""
    insights = []

    splits = type_counts.get("game_split", 0)
    if splits > 0:
        insights.append(
            f"Games were split {splits} time(s) — the detector is merging adjacent games. "
            f"The split scan threshold is being lowered automatically."
        )

    removed = type_counts.get("game_removed", 0)
    if removed > 0:
        insights.append(
            f"{removed} false-positive game(s) were removed by users."
        )

    added = type_counts.get("game_added", 0)
    if added > 0:
        insights.append(
            f"{added} missed game(s) were added by users."
        )

    if boundary_row and boundary_row[0]:
        avg_start = boundary_row[0]
        if abs(avg_start) > 5:
            direction = "late" if avg_start > 0 else "early"
            insights.append(
                f"Game starts are being detected ~{abs(avg_start):.0f}s too {direction} on average. "
                f"This offset is being applied automatically."
            )

    if boundary_row and boundary_row[1]:
        avg_end = boundary_row[1]
        if abs(avg_end) > 5:
            direction = "early" if avg_end > 0 else "late"
            insights.append(
                f"Game ends are being cut ~{abs(avg_end):.0f}s too {direction} on average. "
                f"This offset is being applied automatically."
            )

    if avg_duration:
        insights.append(
            f"Average corrected game duration: {avg_duration/60:.1f} minutes. "
            f"Games over {avg_duration * 2 / 60:.0f} minutes will be flagged for review."
        )

    if not insights:
        insights.append("Collecting data — more corrections will improve detection accuracy.")

    return insights
