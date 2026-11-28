"""Cleanup utilities for temporary files and old data.

Provides functions to clean up temporary files, delete jobs and their associated files,
and manage S3 storage.
"""

import logging
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Job, Clip, JobStatus
from app.services.storage_factory import get_storage

logger = logging.getLogger(__name__)


def cleanup_temp_files(hours: int = None) -> int:
    """Delete temporary files older than specified hours.

    Args:
        hours: Delete files older than this many hours
               (default: from CLEANUP_AFTER_HOURS setting)

    Returns:
        Number of files deleted
    """
    if hours is None:
        hours = settings.CLEANUP_AFTER_HOURS

    temp_dir = Path(settings.TEMP_DIR)
    if not temp_dir.exists():
        logger.info(f"Temp directory does not exist: {temp_dir}")
        return 0

    cutoff_time = datetime.now(timezone.utc) - timedelta(hours=hours)
    deleted_count = 0

    try:
        for file_path in temp_dir.rglob("*"):
            if not file_path.is_file():
                continue

            # Check file modification time
            file_mtime = datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc)
            if file_mtime < cutoff_time:
                try:
                    file_path.unlink()
                    deleted_count += 1
                    logger.debug(f"Deleted temp file: {file_path}")
                except Exception as e:
                    logger.warning(f"Failed to delete temp file {file_path}: {str(e)}")

        logger.info(f"Cleanup complete: deleted {deleted_count} temp files older than {hours}h")
        return deleted_count

    except Exception as e:
        logger.error(f"Error during temp file cleanup: {str(e)}")
        return deleted_count


def delete_job_files(job_id: str, clip_ids: List[str] = None) -> int:
    """Delete all S3 objects associated with a job (VOD, clips, thumbnails, etc).

    When clip_ids are provided, deletes by exact key instead of listing
    entire directories — much more efficient for large storage buckets.

    Args:
        job_id: UUID of the job as string
        clip_ids: Optional list of clip UUID strings for targeted deletion

    Returns:
        Number of files deleted from S3
    """
    deleted_count = 0

    try:
        storage = get_storage()

        # Delete VOD (prefix is already job-specific, so listing is fine)
        files = storage.list_files(prefix=f"vods/{job_id}")
        for file_key in files:
            try:
                storage.delete_file(file_key)
                deleted_count += 1
                logger.debug(f"Deleted VOD: {file_key}")
            except Exception as e:
                logger.warning(f"Failed to delete VOD {file_key}: {str(e)}")

        # Delete clips and thumbnails by exact key when clip_ids are known
        if clip_ids:
            for clip_id in clip_ids:
                for key in [
                    f"clips/sliced/{clip_id}.mp4",
                    f"clips/final/{clip_id}.mp4",
                    f"clips/thumbnails/{clip_id}.jpg",
                ]:
                    try:
                        storage.delete_file(key)
                        deleted_count += 1
                        logger.debug(f"Deleted: {key}")
                    except Exception as e:
                        # File may not exist (e.g., no thumbnail), that's OK
                        logger.debug(f"Could not delete {key}: {str(e)}")
        else:
            # Fallback: query DB for clip IDs belonging to this job
            try:
                from app.workers.sync_db import get_sync_db
                with get_sync_db() as session:
                    db_clips = session.query(Clip).filter(
                        Clip.job_id == job_id
                    ).all()
                    for clip in db_clips:
                        for key in [
                            f"clips/sliced/{clip.id}.mp4",
                            f"clips/final/{clip.id}.mp4",
                            f"clips/thumbnails/{clip.id}.jpg",
                        ]:
                            try:
                                storage.delete_file(key)
                                deleted_count += 1
                            except Exception:
                                pass
                    if not db_clips:
                        logger.debug(f"No clips found in DB for job {job_id}, nothing to delete")
            except Exception as e:
                logger.warning(f"Fallback clip cleanup failed: {str(e)}")

        logger.info(f"Deleted {deleted_count} S3 files for job {job_id}")
        return deleted_count

    except Exception as e:
        logger.error(f"Error deleting job files from S3: {str(e)}")
        return deleted_count


def cleanup_failed_jobs(session: Session, days: int = 7) -> int:
    """Clean up failed jobs older than specified days.

    Deletes job records and associated S3 files for jobs that failed
    and are older than the specified number of days.

    Args:
        session: Database session
        days: Delete jobs older than this many days

    Returns:
        Number of jobs deleted
    """
    # Use naive UTC to match model's _utcnow() which strips tzinfo
    cutoff_time = datetime.utcnow() - timedelta(days=days)
    deleted_count = 0

    try:
        # Find failed jobs older than cutoff
        result = session.execute(
            select(Job).where(
                (Job.status == JobStatus.ERROR) &
                (Job.created_at < cutoff_time)
            )
        )
        failed_jobs = result.scalars().all()

        for job in failed_jobs:
            try:
                # Delete S3 files
                delete_job_files(str(job.id))

                # Delete from database (cascades to clips)
                session.delete(job)
                deleted_count += 1
                logger.info(f"Deleted failed job: {job.id}")

            except Exception as e:
                logger.warning(f"Failed to delete job {job.id}: {str(e)}")

        session.commit()
        logger.info(f"Cleanup complete: deleted {deleted_count} failed jobs older than {days} days")
        return deleted_count

    except Exception as e:
        logger.error(f"Error during failed job cleanup: {str(e)}")
        session.rollback()
        return deleted_count


async def sweep_stale_jobs(stale_hours: int = 6) -> int:
    """Mark jobs stuck in DETECTING/PROCESSING as ERROR on startup.

    When the server restarts (crash, deploy, etc.), tasks that were mid-flight
    leave jobs in a transient state forever. This sweep catches them.

    Args:
        stale_hours: Jobs in a transient state longer than this are marked ERROR

    Returns:
        Number of stale jobs recovered
    """
    from app.database import AsyncSessionLocal

    # Use naive UTC to match model's _utcnow() which strips tzinfo
    cutoff = datetime.utcnow() - timedelta(hours=stale_hours)

    try:
        # Use manual session management (not async with) to avoid implicit
        # ROLLBACK on __aexit__ with SQLite StaticPool — see database.py:71-75
        session = AsyncSessionLocal()
        try:
            result = await session.execute(
                select(Job).where(
                    Job.status.in_([JobStatus.DETECTING, JobStatus.PROCESSING]),
                    Job.updated_at < cutoff,
                )
            )
            stale_jobs = result.scalars().all()

            if not stale_jobs:
                return 0

            for job in stale_jobs:
                logger.warning(
                    f"Stale job {job.id}: status={job.status}, "
                    f"last updated {job.updated_at} — marking as ERROR"
                )

            await session.execute(
                update(Job)
                .where(
                    Job.status.in_([JobStatus.DETECTING, JobStatus.PROCESSING]),
                    Job.updated_at < cutoff,
                )
                .values(
                    status=JobStatus.ERROR,
                    error_message="Task did not complete — marked stale on server restart",
                )
            )
            await session.commit()
            return len(stale_jobs)
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

    except Exception as e:
        logger.error(f"Stale job sweep failed: {e}")
        return 0
