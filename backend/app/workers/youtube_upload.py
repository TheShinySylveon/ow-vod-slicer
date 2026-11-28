"""Celery task for uploading processed clips to YouTube.

Downloads each clip from S3, uploads to YouTube via the Data API,
and records the resulting video ID on the clip row.
"""

import json
import logging
import tempfile
from pathlib import Path
from typing import Optional
from uuid import UUID

from sqlalchemy import update

from app.config import settings
from app.models import Job, Clip, ClipStatus, AppSetting
from app.services.storage_factory import get_storage
from app.services.youtube import upload_video, TOKEN_KEY
from app.workers.celery_app import celery_app
from app.workers.sync_db import get_sync_db

logger = logging.getLogger(__name__)


def _get_token_data() -> Optional[dict]:
    """Load the YouTube OAuth token from the database."""
    try:
        from app.services.crypto import decrypt_value
        with get_sync_db() as session:
            setting = (
                session.query(AppSetting)
                .filter(AppSetting.key == TOKEN_KEY)
                .first()
            )
            if setting:
                return json.loads(decrypt_value(setting.value))
    except Exception as e:
        logger.error(f"Failed to load YouTube token: {e}")
    return None


def _update_token_data(token_data: dict):
    """Save potentially refreshed token data back to the database."""
    try:
        from app.services.crypto import encrypt_value
        with get_sync_db() as session:
            setting = (
                session.query(AppSetting)
                .filter(AppSetting.key == TOKEN_KEY)
                .first()
            )
            if setting:
                setting.value = encrypt_value(json.dumps(token_data))
                session.commit()
    except Exception as e:
        logger.warning(f"Failed to update YouTube token: {e}")


# Track the last-persisted token to avoid redundant DB writes
_last_persisted_token: Optional[str] = None


def _persist_refreshed_token(token_data: dict):
    """Save token_data if the access token changed since last persist.

    Called after each successful upload to ensure refreshed tokens
    survive worker crashes.
    """
    global _last_persisted_token
    current_token = token_data.get("token")
    if current_token and current_token != _last_persisted_token:
        _update_token_data(token_data)
        _last_persisted_token = current_token


@celery_app.task(
    bind=True,
    max_retries=1,
    time_limit=7200,    # 2 hours (for many large clips)
    soft_time_limit=7000,
)
def upload_job_clips(self, job_id: str, privacy: str = "unlisted") -> dict:
    """Upload all processed clips for a job to YouTube.

    Downloads each clip from S3 to a temp file, uploads to YouTube,
    and stores the video ID on the clip row.
    """
    logger.info(f"Starting YouTube upload for job {job_id}")

    token_data = _get_token_data()
    if not token_data:
        logger.error("No YouTube OAuth token found")
        # Mark clips as failed so they don't stay stuck in "pending" forever
        try:
            with get_sync_db() as session:
                clips = (
                    session.query(Clip)
                    .filter(Clip.job_id == UUID(job_id), Clip.status == ClipStatus.DONE)
                    .all()
                )
                for clip in clips:
                    clip.youtube_upload_status = "error"
                    clip.youtube_upload_error = "YouTube not connected"
                session.commit()
        except Exception:
            pass
        raise RuntimeError("YouTube not connected — no OAuth token found")

    try:
        job_uuid = UUID(job_id)
    except ValueError:
        raise ValueError(f"Invalid job ID: {job_id}")

    storage = get_storage()
    uploaded = 0
    errors = 0

    with get_sync_db() as session:
        job = session.query(Job).filter(Job.id == job_uuid).first()
        if not job:
            return {"error": f"Job {job_id} not found", "job_id": job_id}

        clips = (
            session.query(Clip)
            .filter(
                Clip.job_id == job_uuid,
                Clip.status == ClipStatus.DONE,
                Clip.output_url.isnot(None),
            )
            .order_by(Clip.order_index)
            .all()
        )

        if not clips:
            logger.warning(f"No clips to upload for job {job_id}")
            return {"job_id": job_id, "uploaded": 0, "errors": 0}

        logger.info(f"Uploading {len(clips)} clips to YouTube")

        # Pre-download pipeline: download next clip while current one uploads
        from concurrent.futures import ThreadPoolExecutor, Future

        def _download_clip(clip_obj, dest_dir: str) -> str:
            """Download a clip to dest_dir and return local path."""
            local = str(Path(dest_dir) / f"clip_{clip_obj.id}.mp4")
            storage.download_file(clip_obj.output_url, local)
            return local

        prefetch_future: Optional[Future] = None
        prefetch_tmpdir: Optional[str] = None
        executor = ThreadPoolExecutor(max_workers=1)

        try:
            for i, clip in enumerate(clips):
                clip_title = clip.title or clip.ai_title or f"Game {clip.order_index + 1}"
                clip_desc = clip.description or clip.ai_description or ""
                clip_tags = []
                tag_str = clip.tags or clip.ai_tags or ""
                if isinstance(tag_str, str) and tag_str:
                    clip_tags = [t.strip() for t in tag_str.split(",") if t.strip()]

                # Mark as uploading
                session.execute(
                    update(Clip).where(Clip.id == clip.id).values(
                        youtube_upload_status="uploading",
                        youtube_upload_error=None,
                    )
                )
                session.commit()

                try:
                    # Get current clip's local path (from prefetch or fresh download)
                    if prefetch_future and prefetch_tmpdir:
                        local_path = prefetch_future.result(timeout=600)
                        current_tmpdir = prefetch_tmpdir
                        prefetch_future = None
                        prefetch_tmpdir = None
                    else:
                        current_tmpdir = tempfile.mkdtemp(prefix="yt_clip_")
                        local_path = _download_clip(clip, current_tmpdir)

                    if not Path(local_path).exists():
                        raise ValueError(f"Failed to download clip to {local_path}")

                    # Start pre-fetching the NEXT clip while this one uploads
                    if i + 1 < len(clips):
                        prefetch_tmpdir = tempfile.mkdtemp(prefix="yt_prefetch_")
                        prefetch_future = executor.submit(
                            _download_clip, clips[i + 1], prefetch_tmpdir
                        )

                    file_size = Path(local_path).stat().st_size
                    logger.info(
                        f"Clip {clip.order_index + 1}: {file_size / 1024 / 1024:.0f} MB, "
                        f"uploading as '{clip_title}'"
                    )

                    video_id, video_url = upload_video(
                        token_data=token_data,
                        video_path=local_path,
                        title=clip_title,
                        description=clip_desc,
                        tags=clip_tags,
                        privacy=privacy,
                    )

                    # Persist refreshed token if the OAuth library refreshed it
                    # during the upload (happens when access_token expires mid-upload)
                    _persist_refreshed_token(token_data)

                    # Success — update clip
                    session.execute(
                        update(Clip).where(Clip.id == clip.id).values(
                            youtube_video_id=video_id,
                            youtube_upload_status="done",
                            youtube_upload_error=None,
                        )
                    )
                    session.commit()

                    uploaded += 1
                    logger.info(
                        f"Clip {clip.order_index + 1} uploaded: {video_url}"
                    )

                except Exception as e:
                    error_msg = str(e)[:500]
                    logger.error(
                        f"Failed to upload clip {clip.order_index + 1}: {error_msg}",
                        exc_info=True,
                    )
                    session.execute(
                        update(Clip).where(Clip.id == clip.id).values(
                            youtube_upload_status="error",
                            youtube_upload_error=error_msg,
                        )
                    )
                    session.commit()
                    errors += 1

                finally:
                    # Clean up current clip's temp dir
                    import shutil
                    if current_tmpdir:
                        shutil.rmtree(current_tmpdir, ignore_errors=True)

        finally:
            executor.shutdown(wait=False)
            # Clean up any pending prefetch
            if prefetch_tmpdir:
                import shutil
                shutil.rmtree(prefetch_tmpdir, ignore_errors=True)

    result = {
        "job_id": job_id,
        "uploaded": uploaded,
        "errors": errors,
        "total": len(clips),
    }
    logger.info(f"YouTube upload complete: {result}")
    return result
