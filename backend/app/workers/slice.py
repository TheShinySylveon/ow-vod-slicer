"""Video slicing worker for extracting clip segments from VOD.

Coordinator pattern: process_all_clips downloads the VOD once and processes
all clips sequentially, eliminating N redundant downloads. Individual
slice_clip is kept for manual retries.
"""

import logging
import tempfile
from pathlib import Path
from typing import Optional
from uuid import UUID

try:
    from celery.exceptions import SoftTimeLimitExceeded
except ImportError:
    # Desktop mode: Celery is not installed; define a stub exception
    # that will never be raised but allows except clauses to compile.
    class SoftTimeLimitExceeded(Exception):
        pass
from sqlalchemy import select, update

from app.workers.sync_db import get_sync_db
from app.services.storage_factory import get_storage
from app.services.ffmpeg import FFmpegService
from app.models import Clip, ClipStatus, Job, JobStatus
from app.workers.celery_app import celery_app
from app.services.progress import (
    init_processing_progress, mark_clip_processing,
    mark_clip_done, mark_clip_error, clear_processing_progress,
)

logger = logging.getLogger(__name__)


def _process_single_clip(
    clip_id: str,
    clip_start: float,
    clip_end: float,
    vod_path: str,
    tmpdir_path: Path,
    storage,
    ffmpeg_service: FFmpegService,
    outro_url: Optional[str] = None,
) -> dict:
    """Process a single clip: slice, optionally concat outro, generate thumbnail, upload.

    Args:
        clip_id: UUID string of the clip
        clip_start: Start timestamp in seconds
        clip_end: End timestamp in seconds
        vod_path: Path to the downloaded VOD file
        tmpdir_path: Temp directory for working files
        storage: S3 storage service
        ffmpeg_service: FFmpeg service
        outro_url: Optional S3 key of outro video to concat

    Returns:
        Result dict with clip_id, s3_key, status
    """
    temp_clip_path = str(tmpdir_path / f"clip_{clip_id}.mp4")
    temp_outro_path = None
    temp_concat_path = None

    try:
        duration = clip_end - clip_start
        logger.info(f"Slicing clip {clip_id}: {clip_start:.1f}s - {clip_end:.1f}s ({duration:.1f}s)")

        # Slice video — try stream copy first, fall back to re-encode
        slice_success = False
        try:
            ffmpeg_service.slice_video_copy(vod_path, temp_clip_path, clip_start, clip_end)
            slice_success = True
            logger.info(f"Clip {clip_id}: stream copy succeeded")
        except Exception as copy_error:
            logger.warning(f"Clip {clip_id}: stream copy failed ({copy_error}), re-encoding")
            if Path(temp_clip_path).exists():
                Path(temp_clip_path).unlink()
            ffmpeg_service.slice_video_encode(vod_path, temp_clip_path, clip_start, clip_end)
            slice_success = True

        if not slice_success or not Path(temp_clip_path).exists():
            raise ValueError(f"Slicing failed for clip {clip_id}")

        clip_size = Path(temp_clip_path).stat().st_size
        logger.info(f"Clip {clip_id}: sliced {clip_size / 1024 / 1024:.1f} MB")

        # Concat outro if provided
        final_path = temp_clip_path
        if outro_url:
            try:
                temp_outro_path = str(tmpdir_path / f"outro_{clip_id}.mp4")
                storage.download_file(outro_url, temp_outro_path)

                # FFmpegService.concat_videos uses a concat demuxer file
                concat_list_path = str(tmpdir_path / f"concat_list_{clip_id}.txt")
                with open(concat_list_path, "w") as f:
                    f.write(f"file '{temp_clip_path}'\n")
                    f.write(f"file '{temp_outro_path}'\n")

                temp_concat_path = str(tmpdir_path / f"concat_{clip_id}.mp4")
                ffmpeg_service.concat_videos(concat_list_path, temp_concat_path)

                if Path(temp_concat_path).exists():
                    final_path = temp_concat_path
                    logger.info(f"Clip {clip_id}: outro concatenated")
            except Exception as e:
                logger.warning(f"Clip {clip_id}: outro concat failed ({e}), using clip without outro")

        # Generate thumbnail
        thumbnail_s3_key = None
        try:
            thumb_path = str(tmpdir_path / f"thumb_{clip_id}.jpg")
            thumbnail_s3_key = _generate_thumbnail(
                final_path, thumb_path, clip_id, storage
            )
        except Exception as e:
            logger.warning(f"Clip {clip_id}: thumbnail generation failed ({e})")

        # Upload to S3
        s3_key = f"clips/sliced/{clip_id}.mp4"
        storage.upload_file_path(final_path, s3_key, "video/mp4")
        logger.info(f"Clip {clip_id}: uploaded to {s3_key}")

        return {
            "clip_id": clip_id,
            "s3_key": s3_key,
            "thumbnail_key": thumbnail_s3_key,
            "status": "success",
        }

    finally:
        # Clean up temp files for this clip
        concat_list = str(tmpdir_path / f"concat_list_{clip_id}.txt")
        for p in [temp_clip_path, temp_outro_path, temp_concat_path, concat_list]:
            if p and Path(p).exists():
                try:
                    Path(p).unlink()
                except Exception:
                    pass


def _generate_thumbnail(
    video_path: str,
    thumb_path: str,
    clip_id: str,
    storage,
) -> Optional[str]:
    """Generate a thumbnail from a video clip and upload to S3.

    Extracts a frame at 10% into the clip (to avoid black frames at start)
    and scores it for visual interest.

    Returns:
        S3 key of the uploaded thumbnail, or None on failure
    """
    import subprocess

    # Extract frame at ~10% into the video
    try:
        # Get duration
        probe_cmd = [
            "ffprobe", "-v", "quiet", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", video_path
        ]
        result = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=10)
        duration = float(result.stdout.strip()) if result.stdout.strip() else 10.0
    except Exception:
        duration = 10.0

    # Seek to 10% of duration for a good gameplay frame
    seek_time = max(1.0, duration * 0.1)

    cmd = [
        "ffmpeg", "-y", "-ss", str(seek_time),
        "-i", video_path,
        "-frames:v", "1",
        "-q:v", "2",
        "-vf", "scale=640:-1",
        thumb_path,
    ]
    subprocess.run(cmd, capture_output=True, timeout=30)

    if not Path(thumb_path).exists() or Path(thumb_path).stat().st_size == 0:
        return None

    s3_key = f"clips/thumbnails/{clip_id}.jpg"
    storage.upload_file_path(thumb_path, s3_key, "image/jpeg")

    # Clean up local thumbnail
    try:
        Path(thumb_path).unlink()
    except Exception:
        pass

    return s3_key


@celery_app.task(
    bind=True,
    max_retries=2,
    time_limit=18000,   # 5 hours — handles long VODs with many clips
    soft_time_limit=17000,
)
def process_all_clips(self, job_id: str) -> dict:
    """Coordinator task: download VOD once, process all clips sequentially.

    This eliminates N redundant VOD downloads (one per clip) by downloading
    once and processing all clips from the same file.

    Args:
        job_id: UUID of the job

    Returns:
        Result dict with job_id, results per clip, status
    """
    logger.info(f"Starting coordinator task for job {job_id}")

    try:
        job_uuid = UUID(job_id)
    except ValueError:
        raise ValueError(f"Invalid job ID format: {job_id}")

    try:
        with get_sync_db() as session:
            job = session.query(Job).filter(Job.id == job_uuid).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")

            clips = (
                session.query(Clip)
                .filter(Clip.job_id == job_uuid)
                .order_by(Clip.order_index)
                .all()
            )

            if not clips:
                raise ValueError(f"No clips found for job {job_id}")

            logger.info(f"Job {job_id}: processing {len(clips)} clips")

            # Update job status
            session.execute(
                update(Job).where(Job.id == job_uuid).values(status=JobStatus.PROCESSING)
            )
            session.commit()

            storage = get_storage()
            ffmpeg_service = FFmpegService()

            # In desktop mode, use the file directly from local storage
            # instead of copying multi-GB VODs to a temp directory.
            use_local_path = hasattr(storage, 'get_local_path')
            _tmpdir_ctx = None

            if use_local_path:
                original_vod_path = storage.get_local_path(job.vod_url)
                if not Path(original_vod_path).exists():
                    raise ValueError(f"VOD not found at {original_vod_path}")
                vod_size = Path(original_vod_path).stat().st_size
                logger.info(f"Local VOD: {vod_size / 1024 / 1024:.0f} MB")
                # Work dir for slices, thumbnails, concat lists, and remux copy
                _tmpdir_ctx = tempfile.TemporaryDirectory(prefix="slice_work_")
                tmpdir_path = Path(_tmpdir_ctx.__enter__())
                # Copy VOD to temp dir so remux_to_mp4 doesn't destroy the
                # original storage file (it deletes the input for non-MP4)
                import shutil
                vod_path = str(tmpdir_path / Path(original_vod_path).name)
                shutil.copy2(original_vod_path, vod_path)
                logger.info(f"Copied VOD to work dir for safe remuxing")
            else:
                _tmpdir_ctx = tempfile.TemporaryDirectory(prefix="slice_coord_")
                tmpdir_path = Path(_tmpdir_ctx.__enter__())
                vod_path = str(tmpdir_path / "vod.mp4")
                logger.info(f"Downloading VOD from S3: {job.vod_url}")
                mark_clip_processing(job_id, "__download__")
                storage.download_file(job.vod_url, vod_path)
                if not Path(vod_path).exists():
                    raise ValueError("Failed to download VOD")
                vod_size = Path(vod_path).stat().st_size
                logger.info(f"VOD downloaded: {vod_size / 1024 / 1024:.0f} MB")

            try:
                # Remux non-MP4 containers (Streamlink TS, FLV, etc.)
                vod_path = ffmpeg_service.remux_to_mp4(vod_path)

                # ── Process each clip ──
                results = []
                for idx, clip in enumerate(clips):
                    clip_id_str = str(clip.id)
                    logger.info(f"Processing clip {idx + 1}/{len(clips)}: {clip_id_str}")

                    # Idempotency: skip clips already completed by a previous retry
                    if clip.status == ClipStatus.DONE and clip.output_url:
                        logger.info(
                            f"Clip {clip_id_str}: already DONE (output={clip.output_url}), skipping"
                        )
                        mark_clip_done(job_id, clip_id_str)
                        results.append({
                            "clip_id": clip_id_str,
                            "s3_key": clip.output_url,
                            "status": "success",
                        })
                        continue

                    mark_clip_processing(job_id, clip_id_str)

                    # Update clip status
                    session.execute(
                        update(Clip).where(Clip.id == clip.id).values(status=ClipStatus.PROCESSING)
                    )
                    session.commit()

                    try:
                        result = _process_single_clip(
                            clip_id=clip_id_str,
                            clip_start=clip.start_ts,
                            clip_end=clip.end_ts,
                            vod_path=vod_path,
                            tmpdir_path=tmpdir_path,
                            storage=storage,
                            ffmpeg_service=ffmpeg_service,
                            outro_url=job.outro_url,
                        )

                        # Update clip in DB
                        update_values = {
                            "status": ClipStatus.DONE,
                            "output_url": result["s3_key"],
                        }
                        if result.get("thumbnail_key"):
                            update_values["thumbnail_url"] = result["thumbnail_key"]

                        session.execute(
                            update(Clip).where(Clip.id == clip.id).values(**update_values)
                        )
                        session.commit()

                        mark_clip_done(job_id, clip_id_str)
                        results.append(result)

                        logger.info(f"Clip {clip_id_str}: done")

                    except Exception as clip_err:
                        logger.error(f"Clip {clip_id_str} failed: {clip_err}", exc_info=True)

                        session.execute(
                            update(Clip).where(Clip.id == clip.id).values(status=ClipStatus.ERROR)
                        )
                        session.commit()

                        mark_clip_error(job_id, clip_id_str, str(clip_err))
                        results.append({
                            "clip_id": clip_id_str,
                            "status": "error",
                            "error": str(clip_err),
                        })

                        # On soft time limit, stop processing remaining clips
                        # and finalize with whatever we've completed so far
                        if isinstance(clip_err, SoftTimeLimitExceeded):
                            logger.warning(
                                f"Job {job_id}: soft time limit hit at clip "
                                f"{idx + 1}/{len(clips)} — saving partial results"
                            )
                            break
            finally:
                # Clean up temp directory if we created one (S3/Docker mode)
                if _tmpdir_ctx:
                    _tmpdir_ctx.__exit__(None, None, None)

            # ── Finalize ──
            success_count = sum(1 for r in results if r.get("status") == "success")
            error_count = sum(1 for r in results if r.get("status") == "error")

            if error_count > 0 and success_count == 0:
                final_status = JobStatus.ERROR
            elif error_count > success_count:
                # Majority of clips failed — mark as error with message
                final_status = JobStatus.ERROR
            else:
                final_status = JobStatus.DONE

            error_msg = None
            if error_count > 0 and final_status == JobStatus.ERROR:
                error_msg = f"{error_count} of {len(clips)} clips failed to process"
            elif error_count > 0:
                error_msg = f"{error_count} of {len(clips)} clips had errors but majority succeeded"

            update_values = {"status": final_status}
            if error_msg:
                update_values["error_message"] = error_msg

            session.execute(
                update(Job).where(Job.id == job_uuid).values(**update_values)
            )
            session.commit()

            clear_processing_progress(job_id)

            logger.info(
                f"Coordinator complete: {success_count} succeeded, "
                f"{error_count} failed out of {len(clips)} clips"
            )

            return {
                "job_id": job_id,
                "total_clips": len(clips),
                "success": success_count,
                "errors": error_count,
                "results": results,
                "status": "success" if error_count == 0 else "partial",
            }

    except Exception as exc:
        logger.error(f"Coordinator task failed for job {job_id}: {exc}", exc_info=True)

        try:
            with get_sync_db() as session:
                # Revert any clips stuck in PROCESSING back to ERROR
                session.execute(
                    update(Clip)
                    .where(Clip.job_id == job_uuid, Clip.status == ClipStatus.PROCESSING)
                    .values(status=ClipStatus.ERROR)
                )
                session.execute(
                    update(Job)
                    .where(Job.id == job_uuid)
                    .values(status=JobStatus.ERROR, error_message=str(exc)[:500])
                )
                session.commit()
        except Exception as db_err:
            logger.error(f"Failed to update job status: {db_err}")

        clear_processing_progress(job_id)

        # Don't retry on time limit — already-processed clips are saved
        if isinstance(exc, SoftTimeLimitExceeded):
            return {
                "job_id": job_id,
                "status": "timeout",
                "error": "Processing exceeded time limit — partial results saved",
            }

        raise self.retry(exc=exc, countdown=120 * (2 ** self.request.retries))


@celery_app.task(
    bind=True,
    max_retries=3,
    time_limit=1800,  # 30 minute hard limit
    soft_time_limit=1700,  # 28 minute soft limit
)
def slice_clip(self, clip_id: str) -> dict:
    """Celery task to slice a single video clip from VOD.

    Kept for backward compatibility and manual retries of individual clips.
    For batch processing, use process_all_clips instead.

    Args:
        clip_id: UUID of the clip as string

    Returns:
        Dictionary with task result
    """
    logger.info(f"Starting individual clip slicing for {clip_id}")

    try:
        clip_uuid = UUID(clip_id)
    except ValueError:
        raise ValueError(f"Invalid clip ID format: {clip_id}")

    try:
        with get_sync_db() as session:
            clip = session.query(Clip).filter(Clip.id == clip_uuid).first()
            if not clip:
                raise ValueError(f"Clip {clip_id} not found in database")

            job = session.query(Job).filter(Job.id == clip.job_id).first()
            if not job:
                raise ValueError(f"Job {clip.job_id} not found for clip {clip_id}")

            session.execute(
                update(Clip).where(Clip.id == clip_uuid).values(status=ClipStatus.PROCESSING)
            )
            session.commit()

            storage = get_storage()
            ffmpeg_service = FFmpegService()

            with tempfile.TemporaryDirectory() as tmpdir:
                tmpdir_path = Path(tmpdir)
                vod_path = str(tmpdir_path / "vod.mp4")

                logger.info(f"Downloading VOD from S3: {job.vod_url}")
                storage.download_file(job.vod_url, vod_path)

                if not Path(vod_path).exists():
                    raise ValueError("Failed to download VOD")

                result = _process_single_clip(
                    clip_id=clip_id,
                    clip_start=clip.start_ts,
                    clip_end=clip.end_ts,
                    vod_path=vod_path,
                    tmpdir_path=tmpdir_path,
                    storage=storage,
                    ffmpeg_service=ffmpeg_service,
                    outro_url=job.outro_url,
                )

                update_values = {
                    "status": ClipStatus.DONE,
                    "output_url": result["s3_key"],
                }
                if result.get("thumbnail_key"):
                    update_values["thumbnail_url"] = result["thumbnail_key"]

                session.execute(
                    update(Clip).where(Clip.id == clip_uuid).values(**update_values)
                )
                session.commit()

                return result

    except Exception as exc:
        logger.error(f"Error in slice_clip: {exc}", exc_info=True)

        try:
            with get_sync_db() as session:
                session.execute(
                    update(Clip).where(Clip.id == UUID(clip_id)).values(status=ClipStatus.ERROR)
                )
                session.commit()
        except Exception as db_error:
            logger.error(f"Failed to update clip status: {db_error}")

        raise self.retry(exc=exc, countdown=60 * (2 ** self.request.retries))
