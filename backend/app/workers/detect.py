"""Game detection worker for Overwatch VOD analysis.

Supports two detection modes (configurable via DETECTION_MODE env var):

  "claude_direct" (default, accuracy-first):
    Bypasses noisy histogram-based scene detection entirely.
    1. Coarse pass: Extract 1 frame every N seconds (default 15s),
       send ALL to Claude Vision for classification.
    2. Anchor-based assembly: Find victory/defeat/draw anchors,
       scan backwards for game start (hero_select / first gameplay).
    3. Dense refinement: Re-sample at 3s intervals around each
       detected game boundary for precise start/end timing.

  "scene_change" (fast, lower cost):
    1. FFmpeg extracts frames at 2fps.
    2. HSV histogram comparison finds scene-change transitions.
    3. Only transition frames sent to Claude for classification.
    4. Same anchor-based assembly + boundary refinement.

The claude_direct mode produces dramatically better results because:
  - No false negatives (missed transitions that histogram can't detect)
  - No false positives (histogram noise from lighting changes)
  - Every N seconds we know exactly what's on screen
  - Uniform timeline gives the game assembler clean, reliable data

Pipeline implementation lives in app.workers.detection subpackage:
  - detection.constants: State taxonomy, thresholds, Claude prompt
  - detection.frames: Frame extraction (interval + fps) + scene change
  - detection.classify: Claude Vision classification + feedback prompt
  - detection.assembly: Anchor-based game assembly + orphan detection
  - detection.refinement: Boundary refinement, splitting, end extension
  - detection.calibration: Correction stats + calibration + adaptive thresholds
  - detection.pipelines: Pipeline orchestrators
"""

import logging
import tempfile
from pathlib import Path
from uuid import UUID

try:
    from celery.exceptions import SoftTimeLimitExceeded
except ImportError:
    # Desktop mode: Celery is not installed; define a stub exception
    # that will never be raised but allows except clauses to compile.
    class SoftTimeLimitExceeded(Exception):
        pass
from sqlalchemy import update

from app.config import settings
from app.models import Job, Clip, JobStatus, ClipStatus
from app.services.ffmpeg import FFmpegService
from app.services.progress import clear_progress
from app.services.storage_factory import get_storage
from app.workers.celery_app import celery_app
from app.workers.sync_db import get_sync_db
from app.workers.detection.constants import EXTRACTION_FPS, SCENE_CHANGE_THRESHOLD
from app.workers.detection.pipelines import detect_game_states
from app.workers.detection.region import redetect_region

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    max_retries=3,
    time_limit=14400,   # 4 hours (claude_direct on long VODs)
    soft_time_limit=14000,
)
def detect_games(self, job_id: str) -> dict:
    """Celery task to detect games in uploaded VOD."""
    logger.info(f"Starting game detection for job {job_id} (mode: {settings.DETECTION_MODE})")

    try:
        try:
            job_uuid = UUID(job_id)
        except ValueError:
            raise ValueError(f"Invalid job ID format: {job_id}")

        with get_sync_db() as session:
            job = session.query(Job).filter(Job.id == job_uuid).first()

            if not job:
                raise ValueError(f"Job {job_id} not found in database")

            logger.info(f"Job found: {job.vod_filename}, status: {job.status}")

            # Guard against concurrent detection: only transition from
            # UPLOADING or DETECTING (our own retry). If another task
            # already moved the job past DETECTING, bail out.
            if job.status not in (JobStatus.UPLOADING, JobStatus.DETECTING):
                logger.warning(
                    f"Job {job_id} has status {job.status.value} — "
                    f"skipping detection (likely already processed by another task)"
                )
                return {
                    "job_id": str(job_id),
                    "status": "skipped",
                    "reason": f"Job status is {job.status.value}",
                }

            session.execute(
                update(Job).where(Job.id == job_uuid).values(status=JobStatus.DETECTING)
            )
            session.commit()

            storage = get_storage()

            # In desktop mode, use the file directly from local storage
            # instead of copying 6+ GB to a temp directory.
            use_local_path = hasattr(storage, 'get_local_path')
            _tmpdir_ctx = None

            if use_local_path:
                video_path = storage.get_local_path(job.vod_url)
                if not Path(video_path).exists():
                    raise ValueError(f"VOD not found at {video_path}")
                file_size = Path(video_path).stat().st_size
                logger.info(f"Using local VOD directly: {file_size / 1024 / 1024:.0f} MB (no copy)")
            else:
                _tmpdir_ctx = tempfile.TemporaryDirectory()
                tmpdir = _tmpdir_ctx.__enter__()
                video_path = str(Path(tmpdir) / "vod.mp4")
                logger.info(f"Downloading VOD from S3: {job.vod_url}")
                storage.download_file(job.vod_url, video_path)
                if not Path(video_path).exists():
                    raise ValueError("Failed to download VOD")
                file_size = Path(video_path).stat().st_size
                logger.info(f"VOD downloaded: {file_size / 1024 / 1024:.0f} MB")

            try:
                ffmpeg_service = FFmpegService()

                # Remux non-MP4 containers (e.g. Streamlink MPEG-TS) to MP4
                # for proper seeking and clean stream-copy slicing.
                old_path = video_path
                video_path = ffmpeg_service.remux_to_mp4(video_path)

                # If remuxed in desktop mode, update the storage key + DB
                # so slice.py and the frontend find the MP4 later.
                if video_path != old_path and use_local_path:
                    new_ext = Path(video_path).suffix  # .mp4
                    old_key = job.vod_url
                    new_key = str(Path(old_key).with_suffix(new_ext))
                    if new_key != old_key:
                        job.vod_url = new_key
                        session.execute(
                            update(Job).where(Job.id == job_uuid).values(vod_url=new_key)
                        )
                        session.commit()
                        logger.info(f"Updated VOD storage key: {old_key} -> {new_key}")

                video_info = ffmpeg_service.get_video_info(video_path)
                logger.info(
                    f"Video: {video_info['width']}x{video_info['height']} "
                    f"@ {video_info['fps']:.0f}fps, {video_info['duration']:.0f}s"
                )

                # Run detection (with progress reporting)
                try:
                    detected_games = detect_game_states(
                        video_path,
                        fps=EXTRACTION_FPS,
                        confidence_threshold=SCENE_CHANGE_THRESHOLD,
                        job_id=str(job_id),
                    )
                except SoftTimeLimitExceeded:
                    logger.warning(
                        f"Job {job_id}: soft time limit hit during detection — "
                        f"saving any partial results"
                    )
                    detected_games = []

                # Create clips (idempotency: skip if previous retry already created them)
                existing_clips = (
                    session.query(Clip)
                    .filter(Clip.job_id == job_uuid)
                    .count()
                )
                if existing_clips > 0:
                    logger.warning(
                        f"Job {job_id} already has {existing_clips} clips from a "
                        f"previous attempt — skipping clip creation"
                    )
                else:
                    for order_idx, game in enumerate(detected_games):
                        clip = Clip(
                            job_id=job.id,
                            start_ts=game["start_ts"],
                            end_ts=game["end_ts"],
                            order_index=order_idx,
                            status=ClipStatus.PENDING,
                            game_result=game.get("game_result"),
                            hero=game.get("hero"),
                            map_name=game.get("map_name"),
                            game_mode=game.get("game_mode"),
                            needs_review=game.get("needs_review", False),
                        )
                        session.add(clip)
                        flag = " [NEEDS REVIEW]" if game.get("needs_review") else ""
                        logger.info(
                            f"Clip {order_idx}: [{game['start_ts']:.0f}s - {game['end_ts']:.0f}s] "
                            f"result={game.get('game_result')}{flag}"
                        )

                # Set job status + informational message for zero-game case
                update_values = {"status": JobStatus.REVIEW}
                if not detected_games and existing_clips == 0:
                    update_values["error_message"] = (
                        "No games detected. This may happen if the VOD doesn't contain "
                        "Overwatch gameplay, or if the video quality is too low for AI "
                        "classification. You can try re-running detection or use "
                        "'Re-detect Region' on a specific time range."
                    )
                    logger.warning(f"Job {job_id}: no games detected in VOD")

                session.execute(
                    update(Job).where(Job.id == job_uuid).values(**update_values)
                )
                session.commit()

                logger.info(f"Detection complete: {len(detected_games)} clips created")

                # Clear progress from Redis now that detection is done
                clear_progress(str(job_id))

                return {
                    "job_id": str(job_id),
                    "clips_detected": len(detected_games),
                    "detection_mode": settings.DETECTION_MODE,
                    "status": "success",
                }
            finally:
                # Clean up temp directory if we created one (S3/Docker mode)
                if _tmpdir_ctx:
                    _tmpdir_ctx.__exit__(None, None, None)

    except Exception as exc:
        logger.error(f"Error in detect_games: {exc}", exc_info=True)

        try:
            with get_sync_db() as session:
                try:
                    job_uuid = UUID(job_id)
                except ValueError:
                    job_uuid = job_id

                session.execute(
                    update(Job)
                    .where(Job.id == job_uuid)
                    .values(status=JobStatus.ERROR, error_message=str(exc)[:500])
                )
                session.commit()
        except Exception as db_error:
            logger.error(f"Failed to update job status: {db_error}")

        # Don't retry on time limit — the task will just time out again
        if isinstance(exc, SoftTimeLimitExceeded):
            return {
                "job_id": str(job_id),
                "status": "timeout",
                "error": "Detection exceeded time limit",
            }

        raise self.retry(exc=exc, countdown=60 * (2 ** self.request.retries))


@celery_app.task(
    bind=True,
    max_retries=2,
    time_limit=3600,   # 1 hour (region is much smaller than full VOD)
    soft_time_limit=3400,
)
def redetect_region_task(
    self,
    job_id: str,
    start_time: float,
    end_time: float,
    replace_clip_ids: list = None,
) -> dict:
    """Celery task to re-detect games within a specific region of the VOD.

    Instead of re-running the full detection pipeline, this focuses on
    a specific time range (with padding). After detecting games in the
    region, it replaces the specified clips with the newly detected ones.

    Args:
        job_id: UUID of the job
        start_time: Start of region to re-detect (seconds)
        end_time: End of region to re-detect (seconds)
        replace_clip_ids: List of clip ID strings to replace. If None,
            new clips are appended without removing any.
    """
    logger.info(
        f"Starting region re-detection for job {job_id}: "
        f"[{start_time:.0f}s - {end_time:.0f}s]"
    )

    try:
        job_uuid = UUID(job_id)

        with get_sync_db() as session:
            job = session.query(Job).filter(Job.id == job_uuid).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")

            if job.status not in (JobStatus.REVIEW, JobStatus.DONE):
                raise ValueError(
                    f"Job status is {job.status}; re-detection requires 'review' or 'done'"
                )

            storage = get_storage()
            use_local_path = hasattr(storage, 'get_local_path')
            _tmpdir_ctx = None

            if use_local_path:
                video_path = storage.get_local_path(job.vod_url)
                if not Path(video_path).exists():
                    raise ValueError(f"VOD not found at {video_path}")
            else:
                _tmpdir_ctx = tempfile.TemporaryDirectory()
                tmpdir = _tmpdir_ctx.__enter__()
                video_path = str(Path(tmpdir) / "vod.mp4")
                storage.download_file(job.vod_url, video_path)
                if not Path(video_path).exists():
                    raise ValueError("Failed to download VOD")

            try:
                ffmpeg_service = FFmpegService()
                video_info = ffmpeg_service.get_video_info(video_path)
                video_duration = video_info["duration"]

                # Run region re-detection
                detected_games = redetect_region(
                    video_path,
                    start_time=start_time,
                    end_time=end_time,
                    video_duration=video_duration,
                    job_id=str(job_id),
                )

                # Remove the old clips that are being replaced
                removed_count = 0
                if replace_clip_ids:
                    for clip_id_str in replace_clip_ids:
                        try:
                            clip_uuid = UUID(clip_id_str)
                            clip = session.query(Clip).filter(Clip.id == clip_uuid).first()
                            if clip and clip.job_id == job_uuid:
                                session.delete(clip)
                                removed_count += 1
                        except (ValueError, Exception) as e:
                            logger.warning(f"Failed to remove clip {clip_id_str}: {e}")
                    session.flush()

                # Get the current max order_index for this job
                existing_clips = (
                    session.query(Clip)
                    .filter(Clip.job_id == job_uuid)
                    .order_by(Clip.order_index.desc())
                    .all()
                )
                next_order = (existing_clips[0].order_index + 1) if existing_clips else 0

                # Add newly detected clips
                new_clips = []
                for game in detected_games:
                    clip = Clip(
                        job_id=job_uuid,
                        start_ts=game["start_ts"],
                        end_ts=game["end_ts"],
                        order_index=next_order,
                        status=ClipStatus.PENDING,
                        game_result=game.get("game_result"),
                        hero=game.get("hero"),
                        map_name=game.get("map_name"),
                        game_mode=game.get("game_mode"),
                        needs_review=game.get("needs_review", False),
                    )
                    session.add(clip)
                    new_clips.append(clip)
                    next_order += 1

                # Re-index all clips by start_ts to maintain proper ordering
                session.flush()
                all_clips = (
                    session.query(Clip)
                    .filter(Clip.job_id == job_uuid)
                    .order_by(Clip.start_ts)
                    .all()
                )
                for idx, clip in enumerate(all_clips):
                    clip.order_index = idx

                # Ensure job stays in review status
                session.execute(
                    update(Job).where(Job.id == job_uuid).values(status=JobStatus.REVIEW)
                )
                session.commit()

                clear_progress(str(job_id))

                logger.info(
                    f"Region re-detection complete: removed {removed_count} clips, "
                    f"added {len(new_clips)} clips"
                )

                return {
                    "job_id": str(job_id),
                    "region_start": start_time,
                    "region_end": end_time,
                    "clips_removed": removed_count,
                    "clips_added": len(detected_games),
                    "status": "success",
                }
            finally:
                if _tmpdir_ctx:
                    _tmpdir_ctx.__exit__(None, None, None)

    except Exception as exc:
        logger.error(f"Error in redetect_region_task: {exc}", exc_info=True)
        clear_progress(str(job_id))

        # Surface the error on the job so the frontend can display it
        try:
            with get_sync_db() as session:
                session.execute(
                    update(Job).where(Job.id == UUID(str(job_id))).values(
                        error_message=f"Region re-detection failed: {str(exc)[:200]}",
                    )
                )
                session.commit()
        except Exception:
            pass

        raise self.retry(exc=exc, countdown=30 * (2 ** self.request.retries))
