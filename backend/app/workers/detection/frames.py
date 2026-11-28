"""Frame extraction and scene change detection helpers."""

import logging
import os
import time as _time
import subprocess
import cv2
import numpy as np
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.workers.detection.constants import (
    EXTRACTION_FPS,
    EXTRACTION_WIDTH,
    SCENE_CHANGE_THRESHOLD,
    SCENE_COOLDOWN_FRAMES,
)

logger = logging.getLogger(__name__)


# ── Pixel-based result screen pre-filter ─────────────────────────────
# Victory screens have an extreme golden/warm hue; defeat screens have
# a strong red/dark tint. By checking HSV color distribution, we can
# flag probable results BEFORE sending frames to Claude for confirmation.

def _hsv_result_hint(frame_path: str) -> Optional[str]:
    """Fast pixel-based check for victory/defeat color signatures.

    Returns "victory_hint", "defeat_hint", or None.
    This is a pre-filter only — Claude still makes the final classification.
    """
    frame = cv2.imread(frame_path)
    if frame is None:
        return None

    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    total_pixels = h.size

    # Victory: warm golden tones (hue ~15-35 in OpenCV 0-180 range),
    # high saturation, high value
    golden_mask = (
        (h >= 15) & (h <= 35) &
        (s >= 80) & (v >= 100)
    )
    golden_ratio = np.count_nonzero(golden_mask) / total_pixels

    # Defeat: red tones (hue ~0-10 or ~170-180), with dark overlay
    red_mask = (
        ((h <= 10) | (h >= 170)) &
        (s >= 60) & (v >= 40)
    )
    red_ratio = np.count_nonzero(red_mask) / total_pixels

    # Thresholds tuned conservatively to avoid false positives
    if golden_ratio > 0.15:
        return "victory_hint"
    if red_ratio > 0.12:
        return "defeat_hint"
    return None


def prefilter_result_frames(
    frames: List[Tuple[int, float, str]],
) -> Dict[float, str]:
    """Run pixel-based result detection on all frames.

    Returns a dict mapping timestamp -> hint ("victory_hint" or "defeat_hint")
    for frames that have strong color signatures.
    """
    hints: Dict[float, str] = {}
    for _, timestamp, frame_path in frames:
        hint = _hsv_result_hint(frame_path)
        if hint:
            hints[timestamp] = hint
    return hints


def extract_frames_at_interval(
    video_path: str,
    output_dir: str,
    interval: float,
    width: int = EXTRACTION_WIDTH,
    start_time: float = 0.0,
    end_time: Optional[float] = None,
    video_duration: Optional[float] = None,
) -> Tuple[List[Tuple[int, float, str]], float]:
    """Extract frames at fixed time intervals using ffmpeg.

    Args:
        video_duration: If provided, skip the ffprobe call to get duration.
            Pass this when the caller already has the duration (avoids
            a redundant subprocess spawn per extraction pass).

    Returns:
        Tuple of (list of (frame_idx, timestamp, path), video_duration)
    """
    if video_duration is None:
        probe_cmd = [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video_path,
        ]
        probe = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=30)
        video_duration = float(probe.stdout.strip()) if probe.stdout.strip() else 0.0

    if end_time is None:
        end_time = video_duration

    actual_end = min(end_time, video_duration)
    num_frames = int((actual_end - start_time) / interval) + 1

    logger.info(
        f"Extracting {num_frames} frames at {interval}s intervals "
        f"from {start_time:.0f}s to {actual_end:.0f}s "
        f"(video duration: {video_duration:.0f}s)"
    )

    fps_rate = 1.0 / interval
    output_pattern = os.path.join(output_dir, "frame_%06d.jpg")

    cmd = ["ffmpeg"]
    if start_time > 0:
        cmd += ["-ss", str(start_time)]
    cmd += ["-i", video_path]
    if end_time < video_duration:
        cmd += ["-t", str(end_time - start_time)]
    cmd += [
        "-vf", f"fps={fps_rate},scale={width}:-1",
        "-q:v", "5",
        "-vsync", "vfr",
        "-threads", "0",
        "-y",
        output_pattern,
    ]

    t0 = _time.monotonic()
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)

    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-500:]}")

    frames: List[Tuple[int, float, str]] = []
    frame_files = sorted(Path(output_dir).glob("frame_*.jpg"))
    for idx, fpath in enumerate(frame_files):
        ts = start_time + idx * interval
        frames.append((idx + 1, ts, str(fpath)))

    elapsed = _time.monotonic() - t0
    logger.info(f"Extracted {len(frames)} frames in {elapsed:.0f}s")

    return frames, video_duration


def extract_frames_ffmpeg(
    video_path: str,
    output_dir: str,
    fps: float = EXTRACTION_FPS,
    width: int = EXTRACTION_WIDTH,
    start_time: Optional[float] = None,
    duration: Optional[float] = None,
) -> Tuple[int, float]:
    """Extract frames at target FPS (for scene_change mode)."""
    output_pattern = os.path.join(output_dir, "frame_%06d.jpg")

    cmd = ["ffmpeg"]
    if start_time is not None:
        cmd += ["-ss", str(start_time)]
    cmd += ["-i", video_path]
    if duration is not None:
        cmd += ["-t", str(duration)]
    cmd += [
        "-vf", f"fps={fps},scale={width}:-1",
        "-q:v", "5",
        "-vsync", "vfr",
        "-threads", "0",
        "-y",
        output_pattern,
    ]

    logger.info(f"Extracting frames: fps={fps}, width={width}"
                + (f", start={start_time:.1f}s" if start_time else "")
                + (f", dur={duration:.1f}s" if duration else ""))
    t0 = _time.monotonic()

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)

    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-500:]}")

    count = len(list(Path(output_dir).glob("frame_*.jpg")))
    elapsed = _time.monotonic() - t0

    video_duration = 0.0
    for line in result.stderr.split("\r"):
        if "time=" in line:
            try:
                time_str = line.split("time=")[1].split()[0]
                parts = time_str.split(":")
                video_duration = float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
            except (IndexError, ValueError):
                pass

    logger.info(f"Extraction: {count} frames in {elapsed:.0f}s, duration: {video_duration:.0f}s")
    return count, video_duration


def compute_histogram(frame: np.ndarray) -> np.ndarray:
    """Compute normalized HSV color histogram."""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [50, 60], [0, 180, 0, 256])
    cv2.normalize(hist, hist, 0, 1, cv2.NORM_MINMAX)
    return hist


def detect_scene_changes(
    frames_dir: str,
    total_frames: int,
    fps: float,
    threshold: float = SCENE_CHANGE_THRESHOLD,
    time_offset: float = 0.0,
) -> List[Tuple[int, float, str]]:
    """Find scene-change transitions using histogram comparison (scene_change mode)."""
    logger.info(f"Scanning {total_frames} frames for scene changes (threshold={threshold})")
    t0 = _time.monotonic()

    transitions: List[Tuple[int, float, str]] = []
    prev_hist = None
    last_transition_frame = -SCENE_COOLDOWN_FRAMES - 1

    for frame_num in range(1, total_frames + 1):
        frame_path = os.path.join(frames_dir, f"frame_{frame_num:06d}.jpg")
        frame = cv2.imread(frame_path)
        if frame is None:
            continue

        hist = compute_histogram(frame)

        if prev_hist is not None:
            correlation = cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL)
            if correlation < threshold and (frame_num - last_transition_frame) > SCENE_COOLDOWN_FRAMES:
                timestamp = time_offset + (frame_num - 1) / fps
                transitions.append((frame_num, timestamp, frame_path))
                last_transition_frame = frame_num

        prev_hist = hist

        if frame_num % 2000 == 0:
            logger.info(
                f"Scene scan: {frame_num}/{total_frames} "
                f"({frame_num*100//total_frames}%), "
                f"{len(transitions)} transitions"
            )

    elapsed = _time.monotonic() - t0
    logger.info(f"Scene detection: {len(transitions)} transitions in {elapsed:.0f}s")
    return transitions
