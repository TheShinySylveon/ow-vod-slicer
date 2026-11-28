"""Periodic cleanup tasks for Celery Beat.

These tasks run on a schedule (configured in celery_app.py) to maintain
system hygiene: clearing temp files, removing old failed jobs, and
recovering stale jobs stuck in transient states.
"""

import logging

from app.workers.celery_app import celery_app
from app.services.cleanup import cleanup_temp_files, cleanup_failed_jobs
from app.workers.sync_db import get_sync_db

logger = logging.getLogger(__name__)


@celery_app.task(time_limit=300, soft_time_limit=280)
def periodic_cleanup_temp():
    """Delete temp files older than the configured threshold."""
    try:
        deleted = cleanup_temp_files()
        logger.info(f"Periodic temp cleanup: {deleted} files deleted")
        return {"deleted": deleted}
    except Exception as e:
        logger.error(f"Periodic temp cleanup failed: {e}")
        return {"error": str(e)}


@celery_app.task(time_limit=600, soft_time_limit=540)
def periodic_cleanup_failed_jobs():
    """Delete failed jobs and their S3 files after 7 days."""
    try:
        with get_sync_db() as session:
            deleted = cleanup_failed_jobs(session, days=7)
            logger.info(f"Periodic failed job cleanup: {deleted} jobs deleted")
            return {"deleted": deleted}
    except Exception as e:
        logger.error(f"Periodic failed job cleanup failed: {e}")
        return {"error": str(e)}


@celery_app.task(time_limit=60, soft_time_limit=50)
def periodic_sweep_stale_jobs():
    """Mark jobs stuck in DETECTING/PROCESSING as ERROR."""
    from sqlalchemy import update, select
    from datetime import datetime, timedelta
    from app.models import Job, JobStatus

    # Use naive UTC to match model's _utcnow() which strips tzinfo
    cutoff = datetime.utcnow() - timedelta(hours=6)

    try:
        with get_sync_db() as session:
            stale = (
                session.query(Job)
                .filter(
                    Job.status.in_([JobStatus.DETECTING, JobStatus.PROCESSING]),
                    Job.updated_at < cutoff,
                )
                .all()
            )

            if not stale:
                return {"recovered": 0}

            for job in stale:
                logger.warning(
                    f"Stale job {job.id}: status={job.status}, "
                    f"updated_at={job.updated_at} — marking ERROR"
                )
                job.status = JobStatus.ERROR
                job.error_message = "Task did not complete — recovered by periodic sweep"

            session.commit()
            logger.info(f"Periodic stale sweep: {len(stale)} jobs recovered")
            return {"recovered": len(stale)}

    except Exception as e:
        logger.error(f"Periodic stale sweep failed: {e}")
        return {"error": str(e)}


@celery_app.task(time_limit=300, soft_time_limit=280)
def periodic_cleanup_orphaned_uploads():
    """Abort S3/local multipart uploads older than 24 hours.

    Orphaned uploads accumulate when a user starts uploading and
    closes their browser without completing or aborting the upload.
    """
    try:
        from app.services.storage_factory import get_storage
        storage = get_storage()
        aborted = storage.cleanup_orphaned_multipart_uploads(max_age_hours=24)
        logger.info(f"Periodic orphaned upload cleanup: {aborted} uploads aborted")
        return {"aborted": aborted}
    except Exception as e:
        logger.error(f"Periodic orphaned upload cleanup failed: {e}")
        return {"error": str(e)}
