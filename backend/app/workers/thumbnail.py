"""Thumbnail generation worker for video clips.

Extracts and scores multiple frames, selects the best based on visual interest,
and uploads high-quality thumbnail to S3.
"""

import cv2
import logging
import tempfile
import numpy as np
from pathlib import Path
from typing import Optional, Tuple
from uuid import UUID

from sqlalchemy import update

from app.workers.sync_db import get_sync_db
from app.services.storage_factory import get_storage
from app.services.ffmpeg import FFmpegService
from app.models import Clip
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# YouTube thumbnail specifications
THUMBNAIL_WIDTH = 1280
THUMBNAIL_HEIGHT = 720
THUMBNAIL_QUALITY = 95  # JPEG quality 0-100

# Frame scoring thresholds
MIN_BRIGHTNESS = 30  # Reject very dark frames
MAX_BRIGHTNESS = 225  # Reject very bright frames


def score_frame_quality(frame: np.ndarray) -> Tuple[float, str]:
    """Score a frame for visual interest and suitability as thumbnail.

    Uses multiple metrics:
    - Color variance (higher = more interesting)
    - Edge density (higher = more detailed)
    - Brightness check (reject too dark/too bright)

    Args:
        frame: Input frame as BGR image

    Returns:
        Tuple of (score, reason) where score is 0-1
    """
    if frame is None or frame.size == 0:
        return 0.0, "Empty frame"

    try:
        # Check brightness
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        brightness = cv2.mean(gray)[0]

        if brightness < MIN_BRIGHTNESS:
            return 0.0, f"Too dark (brightness: {brightness:.1f})"

        if brightness > MAX_BRIGHTNESS:
            return 0.0, f"Too bright (brightness: {brightness:.1f})"

        # Calculate color variance using LAB color space
        lab_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
        mean, std = cv2.meanStdDev(lab_frame)
        color_variance = float(np.mean(std))

        # Normalize to 0-1
        max_variance = 100.0
        color_score = min(color_variance / max_variance, 1.0)

        # Calculate edge density using Canny edge detection
        edges = cv2.Canny(gray, 50, 150)
        edge_density = np.mean(edges) / 255.0

        # Check for scene change (high edge density at boundaries)
        top_edges = np.mean(edges[:20, :]) / 255.0
        bottom_edges = np.mean(edges[-20:, :]) / 255.0

        boundary_score = 1.0 - (top_edges + bottom_edges) / 2.0

        # Weighted combination
        final_score = (
            color_score * 0.4 +
            edge_density * 0.4 +
            boundary_score * 0.2
        )

        reason = (
            f"Color: {color_score:.2f}, Edge: {edge_density:.2f}, "
            f"Boundary: {boundary_score:.2f}, Brightness: {brightness:.1f}"
        )

        return float(final_score), reason

    except Exception as e:
        logger.error(f"Error scoring frame: {str(e)}")
        return 0.0, f"Error: {str(e)}"


def extract_candidate_frames(
    video_path: str,
    primary_timestamp: float,
    window_size: float = 5.0,
) -> list[Tuple[np.ndarray, float, float]]:
    """Extract candidate frames for thumbnail selection.

    Extracts:
    1. Frame at primary_timestamp
    2. 5 frames evenly spaced through the clip

    Args:
        video_path: Path to video file
        primary_timestamp: Primary target timestamp (usually 30% into clip)
        window_size: Search window around primary timestamp in seconds

    Returns:
        List of (frame, timestamp, score) tuples
    """
    logger.info(f"Extracting candidate frames from {video_path}")

    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    if fps == 0:
        fps = 30.0

    total_duration = total_frames / fps
    logger.info(f"Video: {total_frames} frames @ {fps} fps, duration: {total_duration:.1f}s")

    candidates: list[Tuple[np.ndarray, float, float]] = []

    # Generate frame positions to extract
    frame_positions = [
        primary_timestamp,  # Primary target
        total_duration * 0.1,  # 10%
        total_duration * 0.25,  # 25%
        total_duration * 0.5,  # 50%
        total_duration * 0.75,  # 75%
        total_duration * 0.9,  # 90%
    ]

    # Also add frames around the primary timestamp
    for offset in [-2.0, -1.0, 1.0, 2.0]:
        frame_positions.append(max(0, min(total_duration, primary_timestamp + offset)))

    frame_positions = sorted(set(frame_positions))

    try:
        for timestamp in frame_positions:
            frame_num = int(timestamp * fps)
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_num)

            ret, frame = cap.read()
            if ret and frame is not None:
                score, _ = score_frame_quality(frame)
                if score > 0:
                    candidates.append((frame, timestamp, score))
                    logger.debug(f"Extracted frame at {timestamp:.2f}s (score: {score:.3f})")

        logger.info(f"Extracted {len(candidates)} candidate frames")
        return candidates

    finally:
        cap.release()


@celery_app.task(
    bind=True,
    max_retries=2,
    time_limit=300,  # 5 minute hard limit
    soft_time_limit=250,  # 4.1 minute soft limit
)
def generate_thumbnail(self, clip_id: str) -> dict:
    """Celery task to generate and upload thumbnail for a clip.

    Extracts multiple candidate frames, scores them for visual interest,
    selects the best, resizes to YouTube thumbnail size, and uploads to S3.

    Args:
        clip_id: UUID of the clip as string

    Returns:
        Dictionary with task result

    Raises:
        Exception: On task failure (will retry with exponential backoff)
    """
    logger.info(f"Starting thumbnail generation for clip {clip_id}")

    temp_clip_path: Optional[str] = None
    temp_thumbnail_path: Optional[str] = None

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
                raise ValueError(f"Clip {clip_id} has no output_url yet")

            logger.info(
                f"Clip found: {clip_id}, duration: {clip.duration:.1f}s, "
                f"output_url: {clip.output_url}"
            )

            storage = get_storage()

            with tempfile.TemporaryDirectory() as tmpdir:
                tmpdir_path = Path(tmpdir)
                temp_clip_path = str(tmpdir_path / "clip.mp4")
                temp_thumbnail_path = str(tmpdir_path / f"thumbnail_{clip_id}.jpg")

                # Download clip from S3
                logger.info(f"Downloading clip from S3: {clip.output_url}")
                storage.download_file(clip.output_url, temp_clip_path)

                if not Path(temp_clip_path).exists():
                    raise ValueError(f"Failed to download clip to {temp_clip_path}")

                clip_file_size = Path(temp_clip_path).stat().st_size
                logger.info(f"Clip downloaded: {clip_file_size / 1024 / 1024:.2f} MB")

                # Extract candidate frames
                primary_timestamp = clip.duration * 0.3

                candidates = extract_candidate_frames(
                    temp_clip_path,
                    primary_timestamp,
                    window_size=5.0,
                )

                if not candidates:
                    raise ValueError("No valid candidate frames found")

                # Score all candidates and select best
                best_frame: Optional[np.ndarray] = None
                best_score: float = -1.0
                best_timestamp: float = 0.0

                for frame, timestamp, _initial_score in candidates:
                    score, reason = score_frame_quality(frame)
                    logger.debug(f"Frame at {timestamp:.2f}s: {reason}")

                    if score > best_score:
                        best_score = score
                        best_frame = frame.copy()
                        best_timestamp = timestamp

                if best_frame is None:
                    raise ValueError("Could not select best frame")

                logger.info(
                    f"Selected best frame at {best_timestamp:.2f}s with score {best_score:.3f}"
                )

                # Resize to YouTube thumbnail dimensions
                thumbnail = cv2.resize(
                    best_frame,
                    (THUMBNAIL_WIDTH, THUMBNAIL_HEIGHT),
                    interpolation=cv2.INTER_LANCZOS4,
                )

                # Encode as high-quality JPEG
                success, buffer = cv2.imencode(
                    ".jpg",
                    thumbnail,
                    [cv2.IMWRITE_JPEG_QUALITY, THUMBNAIL_QUALITY],
                )

                if not success:
                    raise ValueError("Failed to encode thumbnail as JPEG")

                # Write to temporary file
                with open(temp_thumbnail_path, "wb") as f:
                    f.write(buffer.tobytes())

                thumbnail_file_size = Path(temp_thumbnail_path).stat().st_size
                logger.info(f"Thumbnail created: {thumbnail_file_size / 1024:.2f} KB")

                # Upload to S3
                s3_key = f"thumbnails/{clip_id}.jpg"
                logger.info(f"Uploading thumbnail to S3: {s3_key}")
                storage.upload_file_path(temp_thumbnail_path, s3_key, "image/jpeg")

                # Update clip in database
                session.execute(
                    update(Clip)
                    .where(Clip.id == clip_uuid)
                    .values(thumbnail_url=s3_key)
                )
                session.commit()

                logger.info(f"Thumbnail generation complete: {s3_key}")

                return {
                    "clip_id": str(clip_id),
                    "thumbnail_url": s3_key,
                    "timestamp": best_timestamp,
                    "score": best_score,
                    "status": "success",
                }

    except Exception as exc:
        logger.error(f"Error in generate_thumbnail: {str(exc)}", exc_info=True)

        # Don't mark clip as error - thumbnail failure shouldn't block the clip
        # Just log the error and retry

        # Retry with exponential backoff
        raise self.retry(exc=exc, countdown=60 * (2 ** self.request.retries))

    finally:
        # Cleanup temporary files
        for temp_path in [temp_clip_path, temp_thumbnail_path]:
            if temp_path and Path(temp_path).exists():
                try:
                    Path(temp_path).unlink()
                    logger.debug(f"Cleaned up temporary file: {temp_path}")
                except Exception as e:
                    logger.warning(f"Failed to cleanup temp file {temp_path}: {str(e)}")
