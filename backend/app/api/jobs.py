import logging
import os
import shutil
from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update, delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from typing import List, Optional
from uuid import UUID
import tempfile
import zipfile
from pathlib import Path

from app.database import get_db
from app.models import Job, JobStatus, Clip, BoundaryCorrection, CorrectionType, ClassificationFeedback
from app.schemas import (
    JobResponse, JobDetailResponse, JobUpdateSplits, ClipResponse,
    JobDeleteResponse,
)
from app.workers.task_dispatch import dispatch_task
from app.services.storage_factory import get_storage
from app.services.cleanup import delete_job_files
from app.services.progress import get_progress, get_processing_progress, init_processing_progress
from app.auth import verify_auth
from app.errors import safe_error_detail

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/jobs", tags=["jobs"])


async def sync_job_status(db: AsyncSession, job: Job) -> None:
    """Update job status based on clip statuses.

    If all clips are DONE, mark job as DONE.
    If any clip is ERROR, mark job as ERROR.
    """
    from app.models import ClipStatus

    if not job.clips:
        return

    clip_statuses = [clip.status for clip in job.clips]

    # If any clip has error, job has error
    if any(status == ClipStatus.ERROR for status in clip_statuses):
        if job.status != JobStatus.ERROR:
            await db.execute(
                update(Job)
                .where(Job.id == job.id)
                .values(status=JobStatus.ERROR, error_message="One or more clips failed processing")
            )
            await db.commit()

    # If all clips are done, job is done
    elif all(status == ClipStatus.DONE for status in clip_statuses):
        if job.status != JobStatus.DONE:
            await db.execute(
                update(Job)
                .where(Job.id == job.id)
                .values(status=JobStatus.DONE)
            )
            await db.commit()


class DetectRequest(BaseModel):
    """Optional request body for detection endpoint."""
    outro_url: Optional[str] = None


class BatchDetectRequest(BaseModel):
    """Request body for batch detection."""
    job_ids: List[str] = Field(..., max_length=50)
    outro_url: Optional[str] = None


class BatchProcessRequest(BaseModel):
    """Request body for batch processing."""
    job_ids: List[str] = Field(..., max_length=50)


class RedetectRegionRequest(BaseModel):
    """Request body for region re-detection."""
    start_time: float       # Start of region in seconds
    end_time: float         # End of region in seconds
    replace_clip_ids: Optional[List[str]] = None  # Clip IDs to replace


@router.post("/batch-detect", response_model=dict, status_code=202)
async def batch_start_detection(
    request: BatchDetectRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """Start detection on multiple jobs sequentially.

    For each job: validates existence, links outro (per-request or global fallback),
    sets status to DETECTING, and dispatches the detection task.

    Args:
        request: List of job IDs and optional outro URL
        db: Database session
        auth: Authentication (optional)

    Returns:
        Summary of how many jobs were started, skipped, or errored
    """
    started = []
    skipped = []
    errors = []

    # Resolve outro: per-request override, then global fallback
    outro_url = request.outro_url
    if not outro_url:
        from app.models import AppSetting
        from app.api.settings import GLOBAL_OUTRO_KEY
        outro_result = await db.execute(
            select(AppSetting).where(AppSetting.key == GLOBAL_OUTRO_KEY)
        )
        outro_row = outro_result.scalars().first()
        if outro_row and outro_row.value:
            import json
            outro_data = json.loads(outro_row.value)
            outro_url = outro_data.get("outro_url")

    for job_id_str in request.job_ids:
        try:
            job_id = UUID(job_id_str)
            result = await db.execute(
                select(Job)
                .where(Job.id == job_id)
                .options(selectinload(Job.clips))
            )
            job = result.scalars().first()

            if not job:
                errors.append({"job_id": job_id_str, "reason": "Job not found"})
                continue

            if job.status != JobStatus.UPLOADING:
                skipped.append({"job_id": job_id_str, "reason": f"Status is {job.status.value}, expected uploading"})
                continue

            # Link outro if available
            if outro_url:
                await db.execute(
                    update(Job)
                    .where(Job.id == job_id)
                    .values(outro_url=outro_url)
                )

            # Set status to DETECTING
            await db.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(status=JobStatus.DETECTING)
            )
            await db.commit()

            # Dispatch detection task
            dispatch_task(
                "app.workers.detect.detect_games",
                args=(str(job_id),),
                queue="detection",
            )
            started.append(job_id_str)
            logger.info(f"Batch detect: started detection for job {job_id}")

        except ValueError:
            errors.append({"job_id": job_id_str, "reason": "Invalid UUID"})
        except Exception as e:
            logger.error(f"Batch detect: error for job {job_id_str}: {e}", exc_info=True)
            errors.append({"job_id": job_id_str, "reason": str(e)})

    return {
        "started": len(started),
        "skipped": len(skipped),
        "errors": len(errors),
        "started_ids": started,
        "skipped_details": skipped,
        "error_details": errors,
    }


@router.post("/batch-process", response_model=dict, status_code=202)
async def batch_start_processing(
    request: BatchProcessRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """Start processing on multiple reviewed jobs.

    For each job: validates existence and review status, sets status to
    PROCESSING, initializes progress tracking, and dispatches the
    coordinator task.

    Args:
        request: List of job IDs to process
        db: Database session
        auth: Authentication (optional)

    Returns:
        Summary of how many jobs were started, skipped, or errored
    """
    started = []
    skipped = []
    errors = []

    for job_id_str in request.job_ids:
        try:
            job_id = UUID(job_id_str)
            result = await db.execute(
                select(Job)
                .where(Job.id == job_id)
                .options(selectinload(Job.clips))
            )
            job = result.scalars().first()

            if not job:
                errors.append({"job_id": job_id_str, "reason": "Job not found"})
                continue

            if job.status not in [JobStatus.REVIEW, JobStatus.PROCESSING]:
                skipped.append({"job_id": job_id_str, "reason": f"Status is {job.status.value}, expected review"})
                continue

            if not job.clips:
                skipped.append({"job_id": job_id_str, "reason": "No clips to process"})
                continue

            # Update job status
            await db.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(status=JobStatus.PROCESSING)
            )
            await db.commit()

            # Initialize processing progress
            clip_ids = [str(clip.id) for clip in job.clips]
            init_processing_progress(str(job_id), clip_ids)

            # Dispatch coordinator task
            task = dispatch_task(
                "app.workers.slice.process_all_clips",
                args=(str(job_id),),
                queue="processing",
            )
            started.append(job_id_str)
            logger.info(f"Batch process: started processing for job {job_id} (task {task.id})")

        except ValueError:
            errors.append({"job_id": job_id_str, "reason": "Invalid UUID"})
        except Exception as e:
            logger.error(f"Batch process: error for job {job_id_str}: {e}", exc_info=True)
            errors.append({"job_id": job_id_str, "reason": str(e)})

    return {
        "started": len(started),
        "skipped": len(skipped),
        "errors": len(errors),
        "started_ids": started,
        "skipped_details": skipped,
        "error_details": errors,
    }


@router.post("/{job_id}/detect", response_model=JobDetailResponse, status_code=202)
async def start_detection(
    job_id: UUID,
    request_data: Optional[DetectRequest] = Body(default=None),
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> JobDetailResponse:
    """
    Start game detection for an uploaded VOD.

    Kicks off detection task in background. Optionally links an outro video.

    Args:
        job_id: UUID of the uploaded VOD job
        request_data: Optional body with outro_url
        db: Database session
        auth: Authentication (optional, based on config)

    Returns:
        Job details (status will be DETECTING)

    Raises:
        HTTPException: If job not found
    """
    try:
        # Get the job
        result = await db.execute(
            select(Job)
            .where(Job.id == job_id)
            .options(selectinload(Job.clips))
        )
        job = result.scalars().first()

        if not job:
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

        # Prevent double-dispatch: reject if already detecting or beyond
        if job.status == JobStatus.DETECTING:
            raise HTTPException(
                status_code=409,
                detail="Detection is already running for this job",
            )
        if job.status not in (JobStatus.UPLOADING, JobStatus.DETECTING):
            raise HTTPException(
                status_code=409,
                detail=f"Job status is '{job.status.value}' — detection can only start from 'uploading'",
            )

        # Link outro to job: per-job override takes priority, then global default
        outro_url = None
        if request_data and request_data.outro_url:
            outro_url = request_data.outro_url
        else:
            # Fall back to global outro setting
            from app.models import AppSetting
            from app.api.settings import GLOBAL_OUTRO_KEY
            outro_result = await db.execute(
                select(AppSetting).where(AppSetting.key == GLOBAL_OUTRO_KEY)
            )
            outro_row = outro_result.scalars().first()
            if outro_row and outro_row.value:
                import json
                outro_data = json.loads(outro_row.value)
                outro_url = outro_data.get("outro_url")

        if outro_url:
            await db.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(outro_url=outro_url)
            )
            await db.commit()
            await db.refresh(job)
            logger.info(f"Linked outro {outro_url} to job {job_id}")

        # Set status to DETECTING immediately (don't wait for Celery worker)
        await db.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(status=JobStatus.DETECTING)
        )
        await db.commit()
        await db.refresh(job)

        logger.info(f"Starting detection task for job {job_id}")

        # Kick off celery detection task
        dispatch_task(
            "app.workers.detect.detect_games",
            args=(str(job_id),),
            queue="detection",
        )

        return JobDetailResponse.model_validate(job)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error starting detection: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to start detection"))


@router.post("/{job_id}/redetect-region", response_model=dict, status_code=202)
async def redetect_region(
    job_id: UUID,
    request: RedetectRegionRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """Re-detect games within a specific time region of the VOD.

    Instead of re-running the full detection pipeline, this focuses on a
    specific time range. Useful when the user has corrected boundaries and
    wants the AI to re-analyze only the affected area.

    Args:
        job_id: UUID of the job
        request: Region start/end times and optional clip IDs to replace
        db: Database session
        auth: Authentication (optional)

    Returns:
        Accepted response with task ID

    Raises:
        HTTPException: If job not found or not in review/done status
    """
    try:
        result = await db.execute(
            select(Job)
            .where(Job.id == job_id)
            .options(selectinload(Job.clips))
        )
        job = result.scalars().first()

        if not job:
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

        if job.status not in (JobStatus.REVIEW, JobStatus.DONE):
            raise HTTPException(
                status_code=409,
                detail=f"Job must be in 'review' or 'done' status, currently '{job.status.value}'"
            )

        if request.start_time >= request.end_time:
            raise HTTPException(
                status_code=400,
                detail="start_time must be less than end_time"
            )

        # Validate clip IDs if provided
        if request.replace_clip_ids:
            existing_ids = {str(c.id) for c in job.clips}
            invalid = [cid for cid in request.replace_clip_ids if cid not in existing_ids]
            if invalid:
                raise HTTPException(
                    status_code=400,
                    detail=f"Clip IDs not found on this job: {invalid}"
                )

        logger.info(
            f"Starting region re-detection for job {job_id}: "
            f"[{request.start_time:.0f}s - {request.end_time:.0f}s], "
            f"replacing {len(request.replace_clip_ids or [])} clips"
        )

        task_result = dispatch_task(
            "app.workers.detect.redetect_region_task",
            args=(str(job_id), request.start_time, request.end_time),
            kwargs={"replace_clip_ids": request.replace_clip_ids},
            queue="detection",
        )

        return {
            "task_id": task_result.id,
            "job_id": str(job_id),
            "region_start": request.start_time,
            "region_end": request.end_time,
            "replace_clip_count": len(request.replace_clip_ids or []),
            "status": "accepted",
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error starting region re-detection: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to start region re-detection"))


@router.get("/{job_id}/progress", response_model=dict)
async def get_detection_progress(
    job_id: UUID,
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """Get real-time detection progress for a job.

    Returns current phase, batch progress, and human-readable status.
    Progress data is stored in Redis by the detection worker.
    """
    progress = get_progress(str(job_id))
    if progress is None:
        return {
            "phase": "unknown",
            "phase_label": "Waiting for detection to start...",
            "current": 0,
            "total": 0,
            "percentage": 0,
            "detail": "",
        }
    return progress


@router.get("/{job_id}/processing-progress", response_model=dict)
async def get_processing_progress_endpoint(
    job_id: UUID,
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """Get real-time processing (clip slicing) progress for a job.

    Returns per-clip status, completed count, and current clip being processed.
    Progress data is stored in Redis by the processing coordinator worker.
    """
    progress = get_processing_progress(str(job_id))
    if progress is None:
        return {
            "total": 0,
            "completed": 0,
            "errors": 0,
            "current_clip": None,
            "clips": [],
        }
    return progress


@router.post("/{job_id}/analyze", response_model=dict, status_code=202)
async def start_analysis(
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """
    Trigger Claude Vision analysis on a job's clips.

    Sends key frames from each detected game to Claude Sonnet for hero,
    map, and metadata extraction.  This is safe to call multiple times —
    it overwrites previous AI metadata.

    Args:
        job_id: UUID of the job
        db: Database session
        auth: Authentication (optional)

    Returns:
        Acknowledgement with Celery task ID
    """
    try:
        result = await db.execute(
            select(Job)
            .where(Job.id == job_id)
            .options(selectinload(Job.clips))
        )
        job = result.scalars().first()

        if not job:
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

        if not job.clips:
            raise HTTPException(status_code=400, detail="No clips to analyze — run detection first")

        logger.info(f"Starting Claude Vision analysis for job {job_id}")

        task = dispatch_task(
            "app.workers.analyze.analyze_clips",
            args=(str(job_id),),
            queue="detection",
        )

        return {
            "job_id": str(job_id),
            "task_id": task.id,
            "message": f"Analysis started for {len(job.clips)} clips",
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error starting analysis: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to start analysis"))


@router.get("", response_model=List[JobResponse])
async def list_jobs(
    db: AsyncSession = Depends(get_db),
    skip: int = 0,
    limit: int = 50,
    auth: Optional[str] = Depends(verify_auth),
) -> List[JobResponse]:
    """
    List all jobs.

    Args:
        db: Database session
        skip: Skip N records
        limit: Limit to N records
        auth: Authentication (optional, based on config)

    Returns:
        List of jobs
    """
    try:
        result = await db.execute(
            select(Job)
            .options(selectinload(Job.clips))
            .order_by(Job.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        jobs = result.scalars().all()

        # Batch sync: collect status updates and commit once
        from app.models import ClipStatus
        status_updates = {}   # job_id -> new_status
        error_updates = {}    # job_id -> error_message
        for job in jobs:
            if not job.clips or job.status not in (JobStatus.PROCESSING, JobStatus.DETECTING):
                continue
            clip_statuses = [clip.status for clip in job.clips]
            if any(s == ClipStatus.ERROR for s in clip_statuses):
                if job.status != JobStatus.ERROR:
                    status_updates[job.id] = JobStatus.ERROR
                    error_updates[job.id] = "One or more clips failed processing"
            elif all(s == ClipStatus.DONE for s in clip_statuses):
                if job.status != JobStatus.DONE:
                    status_updates[job.id] = JobStatus.DONE

        if status_updates:
            for job_id_upd, new_status in status_updates.items():
                values = {"status": new_status}
                if job_id_upd in error_updates:
                    values["error_message"] = error_updates[job_id_upd]
                await db.execute(update(Job).where(Job.id == job_id_upd).values(**values))
            await db.commit()

        return [JobResponse.model_validate(job) for job in jobs]

    except Exception as e:
        logger.error(f"Error listing jobs: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to list jobs"))


@router.get("/{job_id}", response_model=JobDetailResponse)
async def get_job(
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> JobDetailResponse:
    """
    Get job details with clips.

    Args:
        job_id: UUID of the job
        db: Database session
        auth: Authentication (optional, based on config)

    Returns:
        Job details with clips (includes presigned URLs for thumbnails)

    Raises:
        HTTPException: If job not found
    """
    try:
        result = await db.execute(
            select(Job)
            .where(Job.id == job_id)
            .options(selectinload(Job.clips))
        )
        job = result.scalars().first()

        if not job:
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

        # Sync job status based on clip statuses (only for transient states
        # where a worker may have finished but the job status wasn't updated)
        if job.status in (JobStatus.PROCESSING,):
            await sync_job_status(db, job)

        # Generate presigned URLs for clips
        storage = get_storage()
        for clip in job.clips:
            if clip.thumbnail_url:
                try:
                    clip.thumbnail_url = storage.generate_presigned_url(clip.thumbnail_url, expires_in=3600)
                except Exception as e:
                    logger.warning(f"Failed to generate presigned URL for thumbnail: {str(e)}")

        return JobDetailResponse.model_validate(job)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting job: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to get job"))


def _record_corrections(
    db_session,
    job_id: UUID,
    original_clips: list,
    new_clips: list,
) -> list:
    """Compare original detection output to user-corrected clips and record differences.

    Returns list of BoundaryCorrection objects to add to the session.
    """
    corrections = []

    # Build lookup of originals by approximate start time (within 30s)
    originals_by_start = {}
    for clip in original_clips:
        originals_by_start[clip.start_ts] = clip

    # Match new clips to originals using nearest-start heuristic
    matched_originals = set()
    matches = []  # (original, new_clip_data)

    for new_clip in new_clips:
        best_match = None
        best_dist = float('inf')
        for orig in original_clips:
            if orig.start_ts in matched_originals:
                continue
            dist = abs(orig.start_ts - new_clip.start_ts)
            if dist < best_dist and dist < 120:  # Within 2 min = same game
                best_dist = dist
                best_match = orig
        if best_match:
            matched_originals.add(best_match.start_ts)
            matches.append((best_match, new_clip))

    # Unmatched originals = removed games
    for orig in original_clips:
        if orig.start_ts not in matched_originals:
            corrections.append(BoundaryCorrection(
                job_id=job_id,
                correction_type=CorrectionType.GAME_REMOVED,
                original_start_ts=orig.start_ts,
                original_end_ts=orig.end_ts,
                original_game_result=orig.game_result,
                was_flagged=orig.needs_review,
                metadata={"original_duration": orig.end_ts - orig.start_ts},
            ))

    # Unmatched new clips = added games
    matched_new_starts = {nc.start_ts for _, nc in matches}
    for new_clip in new_clips:
        if new_clip.start_ts not in matched_new_starts:
            corrections.append(BoundaryCorrection(
                job_id=job_id,
                correction_type=CorrectionType.GAME_ADDED,
                corrected_start_ts=new_clip.start_ts,
                corrected_end_ts=new_clip.end_ts,
                corrected_game_result=new_clip.game_result,
                metadata={"corrected_duration": new_clip.end_ts - new_clip.start_ts},
            ))

    # Matched pairs: check for boundary adjustments and result corrections
    THRESHOLD = 3.0  # Ignore adjustments smaller than 3 seconds

    for orig, new_clip in matches:
        start_delta = new_clip.start_ts - orig.start_ts
        end_delta = new_clip.end_ts - orig.end_ts
        orig_dur = orig.end_ts - orig.start_ts
        new_dur = new_clip.end_ts - new_clip.start_ts

        # Boundary adjustment
        if abs(start_delta) > THRESHOLD or abs(end_delta) > THRESHOLD:
            corrections.append(BoundaryCorrection(
                job_id=job_id,
                correction_type=CorrectionType.BOUNDARY_ADJUSTED,
                original_start_ts=orig.start_ts,
                original_end_ts=orig.end_ts,
                original_game_result=orig.game_result,
                corrected_start_ts=new_clip.start_ts,
                corrected_end_ts=new_clip.end_ts,
                corrected_game_result=new_clip.game_result,
                start_delta=start_delta,
                end_delta=end_delta,
                duration_delta=new_dur - orig_dur,
                was_flagged=orig.needs_review,
            ))

        # Result correction
        if (new_clip.game_result and orig.game_result
                and new_clip.game_result != orig.game_result):
            corrections.append(BoundaryCorrection(
                job_id=job_id,
                correction_type=CorrectionType.RESULT_CORRECTED,
                original_start_ts=orig.start_ts,
                original_end_ts=orig.end_ts,
                original_game_result=orig.game_result,
                corrected_game_result=new_clip.game_result,
                was_flagged=orig.needs_review,
            ))

    # Detect splits: if one original maps to multiple new clips
    # (the original was wider than any single new clip, and new clips cover its range)
    if len(new_clips) > len(original_clips):
        for orig in original_clips:
            covering = [
                nc for nc in new_clips
                if nc.start_ts >= orig.start_ts - 30 and nc.end_ts <= orig.end_ts + 30
                and nc.start_ts not in matched_new_starts  # not already an "added" game
            ]
            matched_covering = [
                nc for _, nc in matches if _ == orig
            ]
            all_covering = covering + matched_covering
            if len(all_covering) > 1:
                corrections.append(BoundaryCorrection(
                    job_id=job_id,
                    correction_type=CorrectionType.GAME_SPLIT,
                    original_start_ts=orig.start_ts,
                    original_end_ts=orig.end_ts,
                    was_flagged=orig.needs_review,
                    metadata={
                        "original_duration": orig.end_ts - orig.start_ts,
                        "split_into": len(all_covering),
                        "new_durations": [nc.end_ts - nc.start_ts for nc in all_covering],
                    },
                ))

    return corrections


@router.put("/{job_id}/splits", response_model=JobDetailResponse)
async def update_job_splits(
    job_id: UUID,
    update_data: JobUpdateSplits,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> JobDetailResponse:
    """Update clip split points for a job, recording corrections for learning."""
    try:
        result = await db.execute(
            select(Job)
            .where(Job.id == job_id)
            .options(selectinload(Job.clips))
        )
        job = result.scalars().first()

        if not job:
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

        # Validate clip boundaries
        for i, clip_data in enumerate(update_data.clips):
            if clip_data.start_ts < 0:
                raise HTTPException(
                    status_code=400,
                    detail=f"Clip {i}: start_ts ({clip_data.start_ts:.1f}s) cannot be negative",
                )
            if clip_data.end_ts <= clip_data.start_ts:
                raise HTTPException(
                    status_code=400,
                    detail=f"Clip {i}: end_ts ({clip_data.end_ts:.1f}s) must be greater than start_ts ({clip_data.start_ts:.1f}s)",
                )

        # Snapshot original clips BEFORE deletion for diff
        original_clips = list(job.clips) if job.clips else []

        # Record corrections (compare original detection vs user edits)
        if original_clips:
            try:
                corrections = _record_corrections(
                    db, job_id, original_clips, update_data.clips
                )
                for correction in corrections:
                    db.add(correction)
                if corrections:
                    logger.info(
                        f"Recorded {len(corrections)} boundary corrections for job {job_id}: "
                        + ", ".join(c.correction_type.value for c in corrections)
                    )
            except Exception as e:
                # Don't fail the save if correction recording has an issue
                logger.warning(f"Failed to record corrections: {e}")

        # Nullify feedback references to clips being deleted
        clip_ids = [c.id for c in original_clips]
        if clip_ids:
            await db.execute(
                update(ClassificationFeedback)
                .where(ClassificationFeedback.clip_id.in_(clip_ids))
                .values(clip_id=None)
            )

        # Clean up S3/local files for clips being replaced (prevent orphaned files)
        storage_keys_to_delete = []
        for clip in original_clips:
            if clip.output_url:
                storage_keys_to_delete.append(clip.output_url)
            if clip.thumbnail_url:
                storage_keys_to_delete.append(clip.thumbnail_url)
        if storage_keys_to_delete:
            try:
                storage = get_storage()
                for key in storage_keys_to_delete:
                    storage.delete_file(key)
                logger.info(f"Cleaned up {len(storage_keys_to_delete)} orphaned files for job {job_id}")
            except Exception as e:
                logger.warning(f"Failed to clean up orphaned files: {e}")

        # Delete existing clips
        await db.execute(sa_delete(Clip).where(Clip.job_id == job_id))
        await db.flush()

        # Create new clips
        from app.models import ClipStatus

        for order_idx, clip_data in enumerate(update_data.clips):
            clip = Clip(
                job_id=job_id,
                start_ts=clip_data.start_ts,
                end_ts=clip_data.end_ts,
                order_index=order_idx,
                status=ClipStatus.PENDING,
                hero=clip_data.hero,
                map_name=clip_data.map_name,
                game_result=clip_data.game_result,
                game_mode=clip_data.game_mode,
            )
            db.add(clip)

        await db.commit()
        await db.refresh(job)

        logger.info(f"Updated job {job_id} with {len(update_data.clips)} clips")

        return JobDetailResponse.model_validate(job)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating job splits: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to update splits"))


@router.post("/{job_id}/process", response_model=dict, status_code=202)
async def process_job(
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """
    Kick off processing pipeline for a job.

    Uses coordinator pattern: a single task downloads the VOD once and
    processes all clips sequentially, eliminating N redundant downloads.

    Args:
        job_id: UUID of the job
        db: Database session
        auth: Authentication (optional, based on config)

    Returns:
        Status dict with task ID

    Raises:
        HTTPException: If job not found or already processing
    """
    try:
        result = await db.execute(
            select(Job)
            .where(Job.id == job_id)
            .options(selectinload(Job.clips))
        )
        job = result.scalars().first()

        if not job:
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

        if job.status not in [JobStatus.REVIEW, JobStatus.PROCESSING]:
            raise HTTPException(
                status_code=400,
                detail=f"Job must be in review or processing status, current: {job.status}",
            )

        # Prevent double-dispatch if already processing (guard against double-click)
        if job.status == JobStatus.PROCESSING:
            raise HTTPException(
                status_code=409,
                detail="Job is already being processed",
            )

        if not job.clips:
            raise HTTPException(status_code=400, detail="No clips to process")

        logger.info(f"Starting processing for job {job_id} with {len(job.clips)} clips")

        # Update job status
        await db.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(status=JobStatus.PROCESSING)
        )
        await db.commit()

        # Initialize processing progress in Redis
        clip_ids = [str(clip.id) for clip in job.clips]
        init_processing_progress(str(job_id), clip_ids)

        # Enqueue single coordinator task
        task = dispatch_task(
            "app.workers.slice.process_all_clips",
            args=(str(job_id),),
            queue="processing",
        )

        logger.info(f"Enqueued coordinator task {task.id} for job {job_id}")

        return {
            "job_id": str(job_id),
            "task_id": task.id,
            "message": f"Processing started for {len(job.clips)} clips",
            "clip_count": len(job.clips),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error processing job: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to process job"))


@router.delete("/{job_id}", response_model=JobDeleteResponse)
async def delete_job(
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> JobDeleteResponse:
    """
    Delete a job and all its associated clips and S3 files.

    Args:
        job_id: UUID of the job
        db: Database session
        auth: Authentication (optional, based on config)

    Returns:
        Confirmation of deletion

    Raises:
        HTTPException: If job not found
    """
    try:
        # Get the job
        result = await db.execute(
            select(Job)
            .where(Job.id == job_id)
            .options(selectinload(Job.clips))
        )
        job = result.scalars().first()

        if not job:
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

        logger.info(f"Deleting job {job_id} and all associated files")

        # Delete S3 files (don't let S3 failures block the DB delete)
        try:
            clip_ids = [str(c.id) for c in job.clips]
            delete_job_files(str(job_id), clip_ids=clip_ids)
        except Exception as e:
            logger.warning(f"S3 cleanup failed for job {job_id}, continuing with DB delete: {e}")

        # Nullify job_id on feedback and corrections so they persist for future learning
        await db.execute(
            update(ClassificationFeedback)
            .where(ClassificationFeedback.job_id == job_id)
            .values(job_id=None)
        )
        await db.execute(
            update(BoundaryCorrection)
            .where(BoundaryCorrection.job_id == job_id)
            .values(job_id=None)
        )

        # Delete the job — CASCADE handles clips
        await db.execute(sa_delete(Job).where(Job.id == job_id))
        await db.commit()

        logger.info(f"Job {job_id} deleted successfully")

        return JobDeleteResponse(
            job_id=job_id,
            message=f"Job and all associated files deleted",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting job: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to delete job"))


@router.get("/{job_id}/download/zip")
async def download_job_zip(
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Stream a zip file of all clips to the browser.

    Builds the zip on disk in a temp directory (so the central directory
    is written correctly), then streams it back with cleanup on finish.
    """
    from starlette.background import BackgroundTask

    result = await db.execute(
        select(Job)
        .where(Job.id == job_id)
        .options(selectinload(Job.clips))
    )
    job = result.scalars().first()

    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    completed_clips = sorted(
        [c for c in job.clips if c.output_url],
        key=lambda c: c.order_index,
    )
    if not completed_clips:
        raise HTTPException(
            status_code=400,
            detail="No completed clips available for download",
        )

    logger.info(f"Building zip for job {job_id} with {len(completed_clips)} clips")

    storage = get_storage()

    # Build zip on disk so the central directory is written correctly
    tmpdir = tempfile.mkdtemp(prefix="zip_")
    zip_path = os.path.join(tmpdir, f"clips_{job_id}.zip")
    skipped = []

    try:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as zf:
            for clip in completed_clips:
                try:
                    # Build clip filename with metadata when available
                    parts = [f"clip_{clip.order_index:02d}"]
                    if clip.hero:
                        parts.append(clip.hero)
                    if clip.map_name:
                        parts.append(clip.map_name)
                    if clip.game_result:
                        parts.append(clip.game_result)
                    arcname = " - ".join(parts) + ".mp4"

                    clip_tmp = os.path.join(tmpdir, f"clip_{clip.id}.mp4")
                    storage.download_file(clip.output_url, clip_tmp)
                    zf.write(clip_tmp, arcname=arcname)
                    os.unlink(clip_tmp)

                except Exception as e:
                    logger.warning(f"Failed to add clip {clip.id} to zip: {e}")
                    skipped.append(str(clip.id))

        if skipped:
            logger.warning(f"Zip for job {job_id}: skipped {len(skipped)} clips")

        file_size = os.path.getsize(zip_path)

        def _iter_zip():
            with open(zip_path, "rb") as f:
                while chunk := f.read(1024 * 1024):  # 1MB chunks
                    yield chunk

        filename = f"clips_{job_id}.zip"
        return StreamingResponse(
            _iter_zip(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Content-Length": str(file_size),
            },
            background=BackgroundTask(shutil.rmtree, tmpdir, ignore_errors=True),
        )

    except Exception:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise
