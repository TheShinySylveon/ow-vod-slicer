"""FFmpeg service for video processing operations.

Provides methods for video probing, slicing, concatenation, normalization, and frame extraction.
All subprocess calls include timeouts and comprehensive error handling.
"""

import json
import logging
import subprocess
import time as _time
from pathlib import Path
from typing import Dict, Optional, List

from app.config import settings

logger = logging.getLogger(__name__)

# FFmpeg/FFprobe subprocess timeout in seconds (configurable via settings)
FFMPEG_TIMEOUT = settings.FFMPEG_TIMEOUT
FFPROBE_TIMEOUT = settings.FFPROBE_TIMEOUT


class FFmpegException(Exception):
    """Base exception for FFmpeg operations."""
    pass


def _log_ffmpeg_duration(operation: str, start_time: float, **extra):
    """Log the duration of an FFmpeg operation."""
    elapsed = _time.monotonic() - start_time
    parts = [f"FFmpeg {operation} completed in {elapsed:.2f}s"]
    for key, value in extra.items():
        parts.append(f"{key}={value}")
    logger.info(" | ".join(parts))


class FFmpegService:
    """Service for FFmpeg video processing operations."""

    @staticmethod
    def get_video_info(file_path: str) -> Dict:
        """Get video information using ffprobe.

        Parses ffprobe JSON output to extract duration, resolution, codec, and fps.

        Args:
            file_path: Path to video file

        Returns:
            Dictionary with video metadata:
                - duration: float (seconds)
                - width: int (pixels)
                - height: int (pixels)
                - codec: str (e.g., "h264")
                - fps: float (frames per second)
                - r_frame_rate: str (e.g., "30/1")

        Raises:
            FFmpegException: If ffprobe fails or no video stream found
        """
        if not Path(file_path).exists():
            raise FFmpegException(f"File not found: {file_path}")

        try:
            logger.info(f"Probing video file: {file_path}")

            cmd = [
                "ffprobe",
                "-v", "error",
                "-show_format",
                "-show_streams",
                "-of", "json",
                file_path,
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=FFPROBE_TIMEOUT,
                check=False,
            )

            if result.returncode != 0:
                error_msg = result.stderr or "Unknown error"
                raise FFmpegException(f"ffprobe failed: {error_msg}")

            try:
                data = json.loads(result.stdout)
            except json.JSONDecodeError as e:
                raise FFmpegException(f"Failed to parse ffprobe output: {str(e)}")

            # Extract video stream info
            video_stream = None
            for stream in data.get("streams", []):
                if stream.get("codec_type") == "video":
                    video_stream = stream
                    break

            if not video_stream:
                raise FFmpegException("No video stream found in file")

            # Extract duration
            duration = float(data["format"].get("duration", 0))
            if duration == 0:
                raise FFmpegException("Could not determine video duration")

            # Extract resolution
            width = int(video_stream.get("width", 0))
            height = int(video_stream.get("height", 0))

            if width == 0 or height == 0:
                raise FFmpegException("Could not determine video resolution")

            # Extract codec
            codec = video_stream.get("codec_name", "unknown")

            # Calculate FPS
            r_frame_rate = video_stream.get("r_frame_rate", "30/1")
            try:
                num, den = map(int, r_frame_rate.split("/"))
                fps = num / den if den > 0 else 30.0
            except (ValueError, ZeroDivisionError):
                fps = 30.0

            result_dict = {
                "duration": duration,
                "width": width,
                "height": height,
                "codec": codec,
                "fps": fps,
                "r_frame_rate": r_frame_rate,
            }

            logger.info(f"Video info: {width}x{height} @ {fps:.2f} fps, duration: {duration:.1f}s")
            return result_dict

        except subprocess.TimeoutExpired:
            raise FFmpegException(f"ffprobe timed out after {FFPROBE_TIMEOUT}s")
        except Exception as e:
            logger.error(f"Failed to get video info for {file_path}: {str(e)}")
            raise FFmpegException(f"Error getting video info: {str(e)}")

    @staticmethod
    def slice_video_copy(
        input_path: str,
        output_path: str,
        start: float,
        end: float,
    ) -> None:
        """Extract video segment using stream copy (fast, no re-encode).

        Args:
            input_path: Path to input video
            output_path: Path to output video
            start: Start timestamp in seconds
            end: End timestamp in seconds

        Raises:
            FFmpegException: If ffmpeg fails
        """
        if not Path(input_path).exists():
            raise FFmpegException(f"Input file not found: {input_path}")

        duration = end - start
        logger.info(f"Slicing video [copy mode]: {input_path} [{start:.1f}s - {end:.1f}s]")
        t0 = _time.monotonic()

        try:
            cmd = [
                "ffmpeg",
                "-ss", str(start),
                "-i", input_path,
                "-t", str(duration),
                "-c:v", "copy",
                "-c:a", "copy",
                "-y",  # Overwrite output
                output_path,
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=FFMPEG_TIMEOUT,
                check=False,
            )

            if result.returncode != 0:
                error_msg = result.stderr or "Unknown error"
                raise FFmpegException(f"ffmpeg slice (copy) failed: {error_msg}")

            if not Path(output_path).exists():
                raise FFmpegException("Output file was not created")

            _log_ffmpeg_duration("slice_copy", t0, duration=f"{duration:.1f}s", output=output_path)

        except subprocess.TimeoutExpired:
            raise FFmpegException(f"ffmpeg slice timed out after {FFMPEG_TIMEOUT}s")
        except Exception as e:
            logger.error(f"Failed to slice video: {str(e)}")
            raise FFmpegException(f"Error slicing video: {str(e)}")

    @staticmethod
    def slice_video_encode(
        input_path: str,
        output_path: str,
        start: float,
        end: float,
        codec: str = "libx264",
        preset: str = "medium",
    ) -> None:
        """Extract video segment with re-encoding.

        Args:
            input_path: Path to input video
            output_path: Path to output video
            start: Start timestamp in seconds
            end: End timestamp in seconds
            codec: Video codec to use (default: libx264)
            preset: Encoding preset for quality/speed trade-off (default: medium)

        Raises:
            FFmpegException: If ffmpeg fails
        """
        if not Path(input_path).exists():
            raise FFmpegException(f"Input file not found: {input_path}")

        duration = end - start
        logger.info(f"Slicing video [encode mode]: {input_path} [{start:.1f}s - {end:.1f}s]")
        t0 = _time.monotonic()

        try:
            cmd = [
                "ffmpeg",
                "-ss", str(start),
                "-i", input_path,
                "-t", str(duration),
                "-c:v", codec,
                "-preset", preset,
                "-c:a", "aac",
                "-y",  # Overwrite output
                output_path,
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=FFMPEG_TIMEOUT,
                check=False,
            )

            if result.returncode != 0:
                error_msg = result.stderr or "Unknown error"
                raise FFmpegException(f"ffmpeg slice (encode) failed: {error_msg}")

            if not Path(output_path).exists():
                raise FFmpegException("Output file was not created")

            _log_ffmpeg_duration("slice_encode", t0, duration=f"{duration:.1f}s", codec=codec, preset=preset)

        except subprocess.TimeoutExpired:
            raise FFmpegException(f"ffmpeg slice timed out after {FFMPEG_TIMEOUT}s")
        except Exception as e:
            logger.error(f"Failed to slice video: {str(e)}")
            raise FFmpegException(f"Error slicing video: {str(e)}")

    @staticmethod
    def concat_videos(concat_file_path: str, output_path: str) -> None:
        """Concatenate videos using FFmpeg concat demuxer.

        The concat_file_path should be a text file with format:
            file '/path/to/video1.mp4'
            file '/path/to/video2.mp4'

        Args:
            concat_file_path: Path to FFmpeg concat demuxer file
            output_path: Path to output video

        Raises:
            FFmpegException: If ffmpeg fails
        """
        if not Path(concat_file_path).exists():
            raise FFmpegException(f"Concat file not found: {concat_file_path}")

        logger.info(f"Concatenating videos: {concat_file_path} -> {output_path}")
        t0 = _time.monotonic()

        try:
            cmd = [
                "ffmpeg",
                "-f", "concat",
                "-safe", "0",
                "-i", concat_file_path,
                "-c", "copy",
                "-y",  # Overwrite output
                output_path,
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=FFMPEG_TIMEOUT,
                check=False,
            )

            if result.returncode != 0:
                error_msg = result.stderr or "Unknown error"
                raise FFmpegException(f"ffmpeg concat failed: {error_msg}")

            if not Path(output_path).exists():
                raise FFmpegException("Output file was not created")

            _log_ffmpeg_duration("concat", t0, output=output_path)

        except subprocess.TimeoutExpired:
            raise FFmpegException(f"ffmpeg concat timed out after {FFMPEG_TIMEOUT}s")
        except Exception as e:
            logger.error(f"Failed to concatenate videos: {str(e)}")
            raise FFmpegException(f"Error concatenating videos: {str(e)}")

    @staticmethod
    def normalize_video(
        input_path: str,
        output_path: str,
        width: Optional[int] = None,
        height: Optional[int] = None,
        fps: Optional[float] = None,
        codec: str = "libx264",
        preset: str = "medium",
    ) -> None:
        """Normalize video to specified codec/resolution/fps.

        Args:
            input_path: Path to input video
            output_path: Path to output video
            width: Target width in pixels (if None, keep original)
            height: Target height in pixels (if None, keep original)
            fps: Target FPS (if None, keep original)
            codec: Video codec (default: libx264)
            preset: Encoding preset (default: medium)

        Raises:
            FFmpegException: If ffmpeg fails
        """
        if not Path(input_path).exists():
            raise FFmpegException(f"Input file not found: {input_path}")

        logger.info(f"Normalizing video: {input_path} -> {output_path}")
        t0 = _time.monotonic()

        try:
            # Get original video info
            info = FFmpegService.get_video_info(input_path)

            target_width = width or info["width"]
            target_height = height or info["height"]
            target_fps = fps or info["fps"]

            # Build filter chain
            filter_parts = []

            if width or height:
                filter_parts.append(f"scale={target_width}:{target_height}")

            if fps:
                filter_parts.append(f"fps={target_fps}")

            filter_str = ",".join(filter_parts) if filter_parts else None

            cmd = [
                "ffmpeg",
                "-i", input_path,
                "-c:v", codec,
                "-preset", preset,
                "-c:a", "aac",
                "-y",  # Overwrite output
            ]

            if filter_str:
                cmd.extend(["-vf", filter_str])

            cmd.append(output_path)

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=FFMPEG_TIMEOUT,
                check=False,
            )

            if result.returncode != 0:
                error_msg = result.stderr or "Unknown error"
                raise FFmpegException(f"ffmpeg normalize failed: {error_msg}")

            if not Path(output_path).exists():
                raise FFmpegException("Output file was not created")

            _log_ffmpeg_duration(
                "normalize", t0,
                resolution=f"{target_width}x{target_height}",
                fps=f"{target_fps:.2f}",
            )

        except subprocess.TimeoutExpired:
            raise FFmpegException(f"ffmpeg normalize timed out after {FFMPEG_TIMEOUT}s")
        except Exception as e:
            logger.error(f"Failed to normalize video: {str(e)}")
            raise FFmpegException(f"Error normalizing video: {str(e)}")

    @staticmethod
    def extract_frame(
        video_path: str,
        timestamp: float,
        output_path: str,
        quality: int = 2,
    ) -> None:
        """Extract a single frame from video at given timestamp.

        Args:
            video_path: Path to video file
            timestamp: Timestamp in seconds
            output_path: Path to save frame as image file
            quality: JPEG quality (0-5, lower is better quality, default 2)

        Raises:
            FFmpegException: If ffmpeg fails
        """
        if not Path(video_path).exists():
            raise FFmpegException(f"Input file not found: {video_path}")

        logger.info(f"Extracting frame from {video_path} at {timestamp:.2f}s")

        try:
            cmd = [
                "ffmpeg",
                "-ss", str(timestamp),
                "-i", video_path,
                "-vframes", "1",
                "-q:v", str(quality),
                "-y",  # Overwrite output
                output_path,
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=FFMPEG_TIMEOUT,
                check=False,
            )

            if result.returncode != 0:
                error_msg = result.stderr or "Unknown error"
                raise FFmpegException(f"ffmpeg extract_frame failed: {error_msg}")

            if not Path(output_path).exists():
                raise FFmpegException("Frame file was not created")

            logger.info(f"Frame extracted to {output_path}")

        except subprocess.TimeoutExpired:
            raise FFmpegException(f"ffmpeg extract_frame timed out after {FFMPEG_TIMEOUT}s")
        except Exception as e:
            logger.error(f"Failed to extract frame: {str(e)}")
            raise FFmpegException(f"Error extracting frame: {str(e)}")

    @staticmethod
    def remux_to_mp4(input_path: str) -> str:
        """Remux a video to MP4 container if needed (stream copy, no re-encode).

        Streamlink VODs are typically MPEG-TS containers that can't be seeked
        in Windows Media Player/Explorer and produce broken keyframes when
        stream-copy slicing. This remuxes them to MP4 with faststart for
        proper seeking support.

        Args:
            input_path: Path to video file

        Returns:
            Path to the MP4 file. If the input was already MP4, returns
            input_path unchanged. Otherwise returns the new .mp4 path
            (original file is deleted).

        Raises:
            FFmpegException: If ffprobe or ffmpeg fails
        """
        if not Path(input_path).exists():
            raise FFmpegException(f"File not found: {input_path}")

        # Probe the container format
        try:
            cmd = [
                "ffprobe",
                "-v", "error",
                "-show_entries", "format=format_name",
                "-of", "default=noprint_wrappers=1:nokey=1",
                input_path,
            ]
            result = subprocess.run(
                cmd, capture_output=True, text=True,
                timeout=FFPROBE_TIMEOUT, check=False,
            )
            if result.returncode != 0:
                raise FFmpegException(f"ffprobe failed: {result.stderr}")

            format_name = result.stdout.strip().lower()
        except subprocess.TimeoutExpired:
            raise FFmpegException(f"ffprobe timed out after {FFPROBE_TIMEOUT}s")

        # Check if already MP4 — format_name can be comma-separated (e.g. "mov,mp4,m4a")
        mp4_formats = {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"}
        detected_formats = {f.strip() for f in format_name.split(",")}
        if detected_formats & mp4_formats:
            logger.info(f"Already MP4 container ({format_name}), skipping remux")
            return input_path

        # Remux to MP4
        input_p = Path(input_path)
        output_path = str(input_p.with_suffix(".mp4"))

        # If input is already .mp4 extension but wrong container, use a temp name
        if output_path == input_path:
            output_path = str(input_p.with_suffix(".remuxed.mp4"))

        logger.info(f"Remuxing {format_name} -> MP4: {input_path}")
        t0 = _time.monotonic()

        try:
            cmd = [
                "ffmpeg",
                "-i", input_path,
                "-c", "copy",
                "-movflags", "+faststart",
                "-y",
                output_path,
            ]
            result = subprocess.run(
                cmd, capture_output=True, text=True,
                timeout=FFMPEG_TIMEOUT, check=False,
            )
            if result.returncode != 0:
                raise FFmpegException(f"ffmpeg remux failed: {result.stderr}")

            if not Path(output_path).exists():
                raise FFmpegException("Remuxed file was not created")

            output_size = Path(output_path).stat().st_size
            input_size = input_p.stat().st_size

            # Delete the original non-MP4 file
            input_p.unlink()
            _log_ffmpeg_duration(
                "remux", t0,
                size=f"{input_size / 1024 / 1024:.0f}MB->{output_size / 1024 / 1024:.0f}MB",
            )
            return output_path

        except subprocess.TimeoutExpired:
            raise FFmpegException(f"ffmpeg remux timed out after {FFMPEG_TIMEOUT}s")
        except FFmpegException:
            raise
        except Exception as e:
            logger.error(f"Failed to remux video: {str(e)}")
            raise FFmpegException(f"Error remuxing video: {str(e)}")
