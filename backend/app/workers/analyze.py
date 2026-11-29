"""Claude Vision analysis worker for generating YouTube metadata.

After game detection and clip creation, this worker extracts key frames
per clip and sends them to Claude Sonnet's vision API to generate:
  - Suggested YouTube title, description, and tags

Hero, map, and game result are set manually by the user in the review UI.

The worker is a Celery task that operates on a whole job at once
(all clips for that job).
"""

import base64
import json
import logging
import tempfile
from pathlib import Path
from typing import Dict, List, Optional
from uuid import UUID

import anthropic
from sqlalchemy import update

from app.config import settings
from app.models import Job, Clip, JobStatus, ClipStatus
from app.services.claude import (
    ClaudeFatalError,
    ClaudeResponseError,
    create_message,
    current_api_key,
    make_client,
)
from app.services.ffmpeg import FFmpegService
from app.services.storage_factory import get_storage
from app.workers.celery_app import celery_app
from app.workers.sync_db import get_sync_db

logger = logging.getLogger(__name__)

# Number of key frames to extract per clip for analysis
FRAMES_PER_CLIP = settings.ANALYSIS_FRAMES_PER_CLIP

# System prompt for Claude Vision
ANALYSIS_SYSTEM_PROMPT = """You are an expert Overwatch 2 content creator. You will be shown screenshots from an Overwatch 2 gameplay recording. Your job is to generate compelling YouTube metadata based on what you see.

## WHAT TO LOOK FOR:
- The game mode (competitive, quick play, etc.)
- The intensity of the gameplay (clutch plays, team fights, etc.)
- Any notable moments visible in the screenshots
- Visual cues about the environment and action

## YOUTUBE METADATA:
- Title: Catchy, under 100 characters. Describe the gameplay vibe — e.g. "Insane Overtime Hold!" or "Aggressive DPS Carry". Avoid generic titles.
- Description: 2-3 sentences about the gameplay. Include placeholder {{SOCIALS}} for streamer socials.
- Tags: 10-15 relevant tags including "Overwatch 2", "OW2", gameplay type, game mode, etc.

Respond ONLY with valid JSON:
{
  "ai_title": "Your Suggested Title Here",
  "ai_description": "Your suggested description here.",
  "ai_tags": "tag1, tag2, tag3, ..."
}"""


def _extract_key_frames(
    vod_path: str, start_ts: float, end_ts: float, output_dir: str
) -> List[str]:
    """Extract key frames from a clip segment for analysis.

    Extracts frames at:
      - 25% into the clip (early gameplay, hero visible)
      - 50% into the clip (mid gameplay, map context)
      - 85% into the clip (late game, possibly result screen)

    Args:
        vod_path: Path to the full VOD file
        start_ts: Clip start timestamp in seconds
        end_ts: Clip end timestamp in seconds
        output_dir: Directory to save extracted frames

    Returns:
        List of paths to extracted frame images
    """
    duration = end_ts - start_ts
    ffmpeg = FFmpegService()
    frame_paths = []

    # Sample at 15%, 35%, 55% of the clip duration
    # (avoids hero_select at start and result/POTG screens at end)
    offsets = [0.15, 0.35, 0.55]

    for i, pct in enumerate(offsets):
        ts = start_ts + (duration * pct)
        frame_path = str(Path(output_dir) / f"frame_{i}.jpg")
        try:
            ffmpeg.extract_frame(vod_path, ts, frame_path, quality=2)
            if Path(frame_path).exists():
                frame_paths.append(frame_path)
                logger.debug(f"Extracted frame at {ts:.1f}s -> {frame_path}")
        except Exception as e:
            logger.warning(f"Failed to extract frame at {ts:.1f}s: {e}")

    return frame_paths


def _encode_image_base64(image_path: str) -> str:
    """Read an image file and return its base64-encoded contents."""
    with open(image_path, "rb") as f:
        return base64.standard_b64encode(f.read()).decode("utf-8")


def _analyze_frames_with_claude(
    frame_paths: List[str],
    clip_index: int,
    game_result_hint: Optional[str] = None,
) -> Dict:
    """Send frames to Claude Vision and parse the structured response.

    Args:
        frame_paths: List of paths to frame images
        clip_index: Clip order index (for logging / context)
        game_result_hint: Optional hint from OpenCV detection (victory/defeat/draw)

    Returns:
        Dict with keys: hero, map_name, game_result, ai_title, ai_description, ai_tags
    """
    api_key = current_api_key()
    if not api_key:
        raise ClaudeFatalError("No Anthropic API key is set. Add one in Settings.")

    client = make_client(api_key)

    # Build content blocks: images + text prompt
    content: list = []

    for i, fp in enumerate(frame_paths):
        img_data = _encode_image_base64(fp)
        content.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": img_data,
            },
        })
        label = ["early gameplay (15%)", "mid gameplay (35%)", "mid-late gameplay (55%)"]
        content.append({
            "type": "text",
            "text": f"Screenshot {i + 1}: {label[i] if i < len(label) else 'gameplay'}",
        })

    # Add final instruction with context
    hint_text = ""
    if game_result_hint:
        hint_text = f"\n\nNote: OpenCV detection suggests the game result is '{game_result_hint}'. Please verify from the screenshots."

    content.append({
        "type": "text",
        "text": f"These are screenshots from Game {clip_index + 1} of an Overwatch 2 VOD. Please analyze them and provide the metadata as described.{hint_text}",
    })

    response_text = ""
    try:
        reply = create_message(
            client,
            model=settings.CLAUDE_MODEL,
            system=ANALYSIS_SYSTEM_PROMPT,
            content=content,
            max_tokens=8000,
        )
        response_text = reply.text

        # Parse JSON from response (handle markdown code blocks)
        json_text = response_text.strip()
        if json_text.startswith("```"):
            # Strip ```json ... ```
            lines = json_text.split("\n")
            json_text = "\n".join(lines[1:-1])

        result = json.loads(json_text)
        logger.info(
            f"Claude analysis for clip {clip_index}: "
            f"title={result.get('ai_title')}"
        )
        return result

    except ClaudeFatalError:
        # Retired model / bad key / rejected request: every clip would fail.
        raise
    except ClaudeResponseError as e:
        logger.error(f"Unusable Claude response for clip {clip_index}: {e}")
        return {}
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse Claude response as JSON: {e}\nRaw: {response_text[:500]}")
        return {}
    except anthropic.APIError as e:
        logger.error(f"Anthropic API error for clip {clip_index}: {e}")
        return {}
    except Exception as e:
        logger.error(f"Unexpected error in Claude analysis for clip {clip_index}: {e}", exc_info=True)
        return {}


@celery_app.task(
    bind=True,
    max_retries=2,
    time_limit=1800,   # 30 min hard limit
    soft_time_limit=1700,
)
def analyze_clips(self, job_id: str) -> dict:
    """Celery task: run Claude Vision analysis on all clips for a job.

    Downloads the VOD once, extracts key frames for each clip, sends them
    to Claude for metadata extraction, and stores the results on the Clip rows.

    Args:
        job_id: UUID of the job as string

    Returns:
        Dict with analysis results summary
    """
    logger.info(f"Starting Claude Vision analysis for job {job_id}")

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
                logger.warning(f"No clips found for job {job_id}")
                return {"job_id": job_id, "clips_analyzed": 0, "status": "no_clips"}

            logger.info(f"Analyzing {len(clips)} clips for job {job_id}")

            # Get VOD path — use local path directly in desktop mode
            # to avoid copying multi-GB files unnecessarily
            storage = get_storage()

            if hasattr(storage, 'get_local_path'):
                vod_path = storage.get_local_path(job.vod_url)
                logger.info(f"Using local VOD path: {vod_path}")
                _vod_tmpdir = None
            else:
                _vod_tmpdir = tempfile.TemporaryDirectory(prefix="analyze_vod_")
                vod_path = str(Path(_vod_tmpdir.name) / "vod.mp4")
                logger.info(f"Downloading VOD from S3: {job.vod_url}")
                storage.download_file(job.vod_url, vod_path)

            if not Path(vod_path).exists():
                raise ValueError(f"VOD not found at {vod_path}")

            try:
              with tempfile.TemporaryDirectory() as tmpdir:

                analyzed_count = 0

                for clip in clips:
                    logger.info(
                        f"Analyzing clip {clip.order_index} "
                        f"[{clip.start_ts:.1f}s - {clip.end_ts:.1f}s]"
                    )

                    # Extract key frames
                    frames_dir = str(Path(tmpdir) / f"clip_{clip.order_index}")
                    Path(frames_dir).mkdir(exist_ok=True)

                    frame_paths = _extract_key_frames(
                        vod_path, clip.start_ts, clip.end_ts, frames_dir
                    )

                    if not frame_paths:
                        logger.warning(
                            f"No frames extracted for clip {clip.order_index}, skipping"
                        )
                        continue

                    # Send to Claude Vision
                    analysis = _analyze_frames_with_claude(
                        frame_paths,
                        clip.order_index,
                        game_result_hint=clip.game_result,
                    )

                    if not analysis:
                        continue

                    # Update clip with AI-generated YouTube metadata only
                    # Hero, map, and game_result are set manually by the user
                    update_values = {}
                    if analysis.get("ai_title"):
                        update_values["ai_title"] = str(analysis["ai_title"])[:200]
                    if analysis.get("ai_description"):
                        update_values["ai_description"] = str(analysis["ai_description"])[:5000]
                    if analysis.get("ai_tags"):
                        update_values["ai_tags"] = str(analysis["ai_tags"])[:500]

                    if update_values:
                        session.execute(
                            update(Clip)
                            .where(Clip.id == clip.id)
                            .values(**update_values)
                        )
                        session.commit()
                        analyzed_count += 1
                        logger.info(
                            f"Updated clip {clip.order_index} with AI metadata: "
                            f"{list(update_values.keys())}"
                        )

                    # Clean up frame files
                    for fp in frame_paths:
                        try:
                            Path(fp).unlink()
                        except Exception:
                            pass

                logger.info(
                    f"Claude Vision analysis complete for job {job_id}: "
                    f"{analyzed_count}/{len(clips)} clips analyzed"
                )

                return {
                    "job_id": job_id,
                    "clips_analyzed": analyzed_count,
                    "total_clips": len(clips),
                    "status": "success",
                }
            finally:
                # Clean up downloaded VOD if we own it (S3 mode)
                if _vod_tmpdir:
                    _vod_tmpdir.cleanup()

    except Exception as exc:
        logger.error(f"Error in analyze_clips: {exc}", exc_info=True)

        # Don't mark the job as errored — analysis is optional enrichment.
        # Just log the error and let the job stay in REVIEW status.
        raise self.retry(exc=exc, countdown=30 * (2 ** self.request.retries))
