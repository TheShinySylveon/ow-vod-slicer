"""Video concatenation worker for merging clips with outro.

Handles probing files for compatibility and using FFmpeg concat demuxer or re-encode.
"""

import logging
import tempfile
from pathlib import Path
from typing import Optional
from uuid import UUID

from sqlalchemy import update

from app.workers.sync_db import get_sync_db
from app.services.storage_factory import get_storage
from app.services.ffmpeg import FFmpegService
from app.models import Clip, ClipStatus
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


def create_concat_file(file_list: list, concat_file_path: str) -> None:
    """Create FFmpeg concat demuxer list file.

    Args:
        file_list: List of file paths to concatenate
        concat_file_path: Path to write concat file to
    """
    with open(concat_file_path, "w") as f:
        for file_path in file_list:
            f.write(f"file '{Path(file_path).absolute()}'\n")

    logger.debug(f"Created concat file with {len(file_list)} files")


@celery_app.task(
    bind=True,
    max_retries=3,
    time_limit=1800,  # 30 minute hard limit
    soft_time_limit=1700,  # 28 minute soft limit
)
def concat_clip_outro(self, clip_id: str, outro_s3_key: Optional[str] = None) -> dict:
    """Celery task to concatenate clip with outro.

    Probes both files for codec/resolution/fps compatibility.
    Uses FFmpeg concat demuxer for fast concatenation if compatible,
    otherwise re-encodes to match clip settings.

    Args:
        clip_id: UUID of the clip as string
        outro_s3_key: S3 key of outro file (optional)

    Returns:
        Dictionary with task result

    Raises:
        Exception: On task failure (will retry with exponential backoff)
    """
    logger.info(f"Starting concat task for clip {clip_id}")

    temp_clip_path: Optional[str] = None
    temp_outro_path: Optional[str] = None
    temp_concat_file: Optional[str] = None
    temp_output_path: Optional[str] = None

    try:
        # Convert string clip_id to UUID
        try:
            clip_uuid = UUID(clip_id)
        except ValueError:
            raise ValueError(f"Invalid clip ID format: {clip_id}")

        with get_sync_db() as session:
            # Get clip from database
            clip = session.query(Clip).filter(Clip.id == clip_uuid).first()

            if not clip:
                raise ValueError(f"Clip {clip_id} not found in database")

            if not clip.output_url:
                raise ValueError(f"Clip {clip_id} has no output_url set")

            logger.info(f"Clip found: {clip_id}, output_url: {clip.output_url}")

            storage = get_storage()
            ffmpeg_service = FFmpegService()

            with tempfile.TemporaryDirectory() as tmpdir:
                tmpdir_path = Path(tmpdir)
                temp_clip_path = str(tmpdir_path / "clip.mp4")
                temp_output_path = str(tmpdir_path / "output.mp4")

                # Download sliced clip from S3
                logger.info(f"Downloading sliced clip from S3: {clip.output_url}")
                storage.download_file(clip.output_url, temp_clip_path)

                if not Path(temp_clip_path).exists():
                    raise ValueError(f"Failed to download clip to {temp_clip_path}")

                clip_file_size = Path(temp_clip_path).stat().st_size
                logger.info(f"Clip downloaded: {clip_file_size / 1024 / 1024:.2f} MB")

                # Get clip properties
                clip_info = ffmpeg_service.get_video_info(temp_clip_path)
                logger.info(
                    f"Clip info: {clip_info['width']}x{clip_info['height']} "
                    f"@ {clip_info['fps']:.2f} fps, codec: {clip_info['codec']}"
                )

                # Check if outro exists and process if it does
                if outro_s3_key and storage.file_exists(outro_s3_key):
                    temp_outro_path = str(tmpdir_path / "outro.mp4")
                    temp_normalized_outro = str(tmpdir_path / "outro_normalized.mp4")
                    temp_concat_file = str(tmpdir_path / "concat.txt")

                    logger.info(f"Downloading outro from S3: {outro_s3_key}")
                    storage.download_file(outro_s3_key, temp_outro_path)

                    if not Path(temp_outro_path).exists():
                        raise ValueError(f"Failed to download outro to {temp_outro_path}")

                    outro_file_size = Path(temp_outro_path).stat().st_size
                    logger.info(f"Outro downloaded: {outro_file_size / 1024 / 1024:.2f} MB")

                    # Get outro properties
                    outro_info = ffmpeg_service.get_video_info(temp_outro_path)
                    logger.info(
                        f"Outro info: {outro_info['width']}x{outro_info['height']} "
                        f"@ {outro_info['fps']:.2f} fps, codec: {outro_info['codec']}"
                    )

                    # Check compatibility
                    is_compatible = (
                        clip_info["width"] == outro_info["width"]
                        and clip_info["height"] == outro_info["height"]
                        and abs(clip_info["fps"] - outro_info["fps"]) < 0.1
                        and clip_info["codec"] == outro_info["codec"]
                    )

                    if is_compatible:
                        logger.info("Clip and outro are compatible, using concat demuxer")
                        # Use fast concat demuxer
                        create_concat_file(
                            [temp_clip_path, temp_outro_path],
                            temp_concat_file,
                        )
                        ffmpeg_service.concat_videos(temp_concat_file, temp_output_path)
                    else:
                        logger.info(
                            "Clip and outro are incompatible, normalizing outro to match"
                        )
                        # Normalize outro to match clip
                        ffmpeg_service.normalize_video(
                            temp_outro_path,
                            temp_normalized_outro,
                            width=clip_info["width"],
                            height=clip_info["height"],
                            fps=clip_info["fps"],
                        )

                        # Now concat
                        create_concat_file(
                            [temp_clip_path, temp_normalized_outro],
                            temp_concat_file,
                        )
                        ffmpeg_service.concat_videos(temp_concat_file, temp_output_path)

                    logger.info("Concatenation complete")
                else:
                    # No outro, just use the clip as output
                    logger.info("No outro provided, using clip as final output")
                    temp_output_path = temp_clip_path

                # Verify output file was created
                if not Path(temp_output_path).exists():
                    raise ValueError("Output file was not created")

                output_file_size = Path(temp_output_path).stat().st_size
                logger.info(f"Output file created: {output_file_size / 1024 / 1024:.2f} MB")

                # Upload to S3
                s3_key = f"clips/final/{clip_id}.mp4"
                logger.info(f"Uploading final clip to S3: {s3_key}")
                storage.upload_file_path(temp_output_path, s3_key, "video/mp4")

                # Update clip in database
                session.execute(
                    update(Clip)
                    .where(Clip.id == clip_uuid)
                    .values(output_url=s3_key)
                )
                session.commit()

                logger.info(f"Concatenation task complete: {s3_key}")

                return {
                    "clip_id": str(clip_id),
                    "output_url": s3_key,
                    "status": "success",
                }

    except Exception as exc:
        logger.error(f"Error in concat_clip_outro: {str(exc)}", exc_info=True)

        # Update clip status to error
        try:
            with get_sync_db() as session:
                try:
                    clip_uuid = UUID(clip_id)
                except ValueError:
                    clip_uuid = clip_id

                session.execute(
                    update(Clip)
                    .where(Clip.id == clip_uuid)
                    .values(status=ClipStatus.ERROR)
                )
                session.commit()
        except Exception as db_error:
            logger.error(f"Failed to update clip status to ERROR: {str(db_error)}")

        # Retry with exponential backoff
        raise self.retry(exc=exc, countdown=60 * (2 ** self.request.retries))

    finally:
        # Cleanup temporary files
        for temp_path in [temp_clip_path, temp_outro_path, temp_concat_file, temp_output_path]:
            if temp_path and Path(temp_path).exists():
                try:
                    Path(temp_path).unlink()
                    logger.debug(f"Cleaned up temporary file: {temp_path}")
                except Exception as e:
                    logger.warning(f"Failed to cleanup temp file {temp_path}: {str(e)}")
