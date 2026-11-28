import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from starlette.background import BackgroundTask
from typing import List, Optional
from uuid import UUID

from app.database import get_db
from app.models import Clip, Job
from app.schemas import (
    ClipResponse,
    DownloadLinksResponse,
    ClipDownloadLink,
    ClipMetadataUpdate,
    BulkMetadataUpdateRequest,
    ClipMetadataItem,
)
from app.services.storage_factory import get_storage
from app.services.ffmpeg import FFmpegService
from app.workers.task_dispatch import dispatch_task
from app.auth import verify_auth
from app.errors import safe_error_detail

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clips", tags=["clips"])


class PresignedUrlRequest(BaseModel):
    """Request for presigned URL."""
    s3_key: str


@router.get("/{clip_id}", response_model=ClipResponse)
async def get_clip(
    clip_id: UUID,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> ClipResponse:
    """
    Get clip details.

    Args:
        clip_id: UUID of the clip
        db: Database session
        auth: Authentication (optional, based on config)

    Returns:
        Clip details

    Raises:
        HTTPException: If clip not found
    """
    try:
        result = await db.execute(
            select(Clip).where(Clip.id == clip_id)
        )
        clip = result.scalars().first()

        if not clip:
            raise HTTPException(status_code=404, detail=f"Clip {clip_id} not found")

        return ClipResponse.model_validate(clip)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting clip: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to get clip"))


@router.post("/{clip_id}/thumbnail", response_model=dict, status_code=202)
async def generate_clip_thumbnail(
    clip_id: UUID,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """
    Generate thumbnail for a clip.

    Extracts multiple candidate frames and selects the best one.

    Args:
        clip_id: UUID of the clip
        db: Database session
        auth: Authentication (optional, based on config)

    Returns:
        Status dict with task ID

    Raises:
        HTTPException: If clip not found or not ready
    """
    try:
        result = await db.execute(
            select(Clip).where(Clip.id == clip_id)
        )
        clip = result.scalars().first()

        if not clip:
            raise HTTPException(status_code=404, detail=f"Clip {clip_id} not found")

        if not clip.output_url:
            raise HTTPException(
                status_code=400,
                detail="Clip does not have output URL yet",
            )

        logger.info(f"Generating thumbnail for clip {clip_id}")

        # Kick off celery thumbnail generation task
        task = dispatch_task(
            "app.workers.thumbnail.generate_thumbnail",
            args=(str(clip_id),),
            queue="processing",
        )

        return {
            "clip_id": str(clip_id),
            "task_id": task.id,
            "message": "Thumbnail generation started",
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating thumbnail: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to generate thumbnail"))


@router.get("/{clip_id}/thumbnail")
async def get_clip_thumbnail(
    clip_id: UUID,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Stream thumbnail image for a clip.

    Returns the thumbnail JPEG directly, proxied from S3.
    """
    try:
        result = await db.execute(select(Clip).where(Clip.id == clip_id))
        clip = result.scalars().first()

        if not clip:
            raise HTTPException(status_code=404, detail=f"Clip {clip_id} not found")

        if not clip.thumbnail_url:
            raise HTTPException(status_code=404, detail="No thumbnail available")

        storage = get_storage()

        if not storage.file_exists(clip.thumbnail_url):
            raise HTTPException(status_code=404, detail="Thumbnail not found in storage")

        # In S3 mode, redirect to a presigned URL to avoid proxying
        if not hasattr(storage, 'get_local_path'):
            from fastapi.responses import RedirectResponse
            url = storage.generate_presigned_url(clip.thumbnail_url, expires_in=300)
            return RedirectResponse(url=url, status_code=302)

        # Desktop mode: serve directly from local storage
        import tempfile
        import os

        # Download to a temp file, then stream it back
        tmp_fd, tmp_path = tempfile.mkstemp(suffix=".jpg")
        os.close(tmp_fd)

        try:
            storage.download_file(clip.thumbnail_url, tmp_path)
        except Exception:
            os.unlink(tmp_path)
            raise HTTPException(status_code=404, detail="Thumbnail not found in storage")

        file_size = os.path.getsize(tmp_path)

        def stream_body():
            try:
                with open(tmp_path, "rb") as f:
                    while True:
                        chunk = f.read(1024 * 1024)
                        if not chunk:
                            break
                        yield chunk
            finally:
                os.unlink(tmp_path)

        return StreamingResponse(
            stream_body(),
            media_type="image/jpeg",
            headers={"Content-Length": str(file_size)},
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error streaming thumbnail: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to stream thumbnail"))


@router.get("/{clip_id}/download")
async def download_clip(
    clip_id: UUID,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Stream clip video with a descriptive filename."""
    import tempfile
    import os

    try:
        result = await db.execute(select(Clip).where(Clip.id == clip_id))
        clip = result.scalars().first()

        if not clip:
            raise HTTPException(status_code=404, detail=f"Clip {clip_id} not found")

        if not clip.output_url:
            raise HTTPException(status_code=404, detail="Clip not yet processed")

        # Build descriptive filename
        parts = [f"clip_{clip.order_index:02d}"]
        if clip.hero:
            parts.append(clip.hero)
        if clip.map_name:
            parts.append(clip.map_name)
        if clip.game_result:
            parts.append(clip.game_result)
        filename = " - ".join(parts) + ".mp4"

        storage = get_storage()

        # In S3 mode, redirect to a presigned URL to avoid proxying
        # the multi-hundred-MB clip through the backend
        if not hasattr(storage, 'get_local_path'):
            from fastapi.responses import RedirectResponse
            url = storage.generate_presigned_url(clip.output_url, expires_in=3600)
            return RedirectResponse(url=url, status_code=302)

        # Desktop mode: stream directly from local storage

        # Download to a temp file, then stream it back with proper filename
        tmp_fd, tmp_path = tempfile.mkstemp(suffix=".mp4")
        os.close(tmp_fd)

        try:
            storage.download_file(clip.output_url, tmp_path)
        except Exception:
            os.unlink(tmp_path)
            raise

        def stream_file():
            try:
                with open(tmp_path, "rb") as f:
                    while True:
                        chunk = f.read(1024 * 1024)  # 1MB chunks
                        if not chunk:
                            break
                        yield chunk
            finally:
                os.unlink(tmp_path)

        file_size = os.path.getsize(tmp_path)

        return StreamingResponse(
            stream_file(),
            media_type="video/mp4",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Content-Length": str(file_size),
            },
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error downloading clip: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to download clip"))


@router.get("/{clip_id}/preview")
async def preview_clip(
    clip_id: UUID,
    with_outro: bool = Query(False, description="Append outro to preview"),
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Generate and stream a preview of a clip, optionally with outro appended.

    For already-processed clips with output_url, streams the existing file.
    For unprocessed clips, slices from the VOD on-the-fly using ultrafast preset
    at reduced resolution for speed.
    """
    try:
        result = await db.execute(
            select(Clip).where(Clip.id == clip_id)
        )
        clip = result.scalars().first()
        if not clip:
            raise HTTPException(status_code=404, detail=f"Clip {clip_id} not found")

        result = await db.execute(select(Job).where(Job.id == clip.job_id))
        job = result.scalars().first()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")

        storage = get_storage()

        # If clip is already processed and no outro requested, stream the existing file
        if clip.output_url and not with_outro:
            # In S3 mode, redirect to presigned URL
            if not hasattr(storage, 'get_local_path'):
                from fastapi.responses import RedirectResponse
                url = storage.generate_presigned_url(clip.output_url, expires_in=600)
                return RedirectResponse(url=url, status_code=302)

            # Desktop mode: stream from local storage
            tmp_fd, tmp_path = tempfile.mkstemp(suffix=".mp4")
            os.close(tmp_fd)
            try:
                storage.download_file(clip.output_url, tmp_path)
            except Exception:
                os.unlink(tmp_path)
                raise HTTPException(status_code=404, detail="Processed clip not found in storage")

            def stream_existing():
                try:
                    with open(tmp_path, "rb") as f:
                        while chunk := f.read(1024 * 1024):
                            yield chunk
                finally:
                    os.unlink(tmp_path)

            return StreamingResponse(
                stream_existing(),
                media_type="video/mp4",
                headers={"Content-Length": str(os.path.getsize(tmp_path))},
            )

        # Generate preview from VOD on-the-fly
        use_local_path = hasattr(storage, 'get_local_path')

        tmpdir = tempfile.mkdtemp(prefix="preview_")

        try:
            if use_local_path:
                vod_input = storage.get_local_path(job.vod_url)
                if not Path(vod_input).exists():
                    raise HTTPException(status_code=404, detail="VOD file not found")
            else:
                # Use a presigned URL so ffmpeg pulls only the needed segment
                # via HTTP range requests — avoids downloading the entire VOD
                vod_input = storage.generate_presigned_url(job.vod_url, expires_in=600)

            # Slice the clip segment with ultrafast preset at 640px width
            preview_path = os.path.join(tmpdir, f"preview_{clip_id}.mp4")
            duration = clip.end_ts - clip.start_ts

            cmd = [
                "ffmpeg", "-y",
                "-ss", str(clip.start_ts),
                "-i", vod_input,
                "-t", str(duration),
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                "-vf", "scale=640:-2",
                "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart",
                preview_path,
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if result.returncode != 0 or not Path(preview_path).exists():
                raise HTTPException(status_code=500, detail="Failed to generate preview")

            # Concat outro if requested
            final_path = preview_path
            if with_outro and job.outro_url:
                try:
                    outro_path = os.path.join(tmpdir, "outro.mp4")
                    storage.download_file(job.outro_url, outro_path)

                    concat_list = os.path.join(tmpdir, "concat.txt")
                    with open(concat_list, "w") as f:
                        f.write(f"file '{preview_path}'\n")
                        f.write(f"file '{outro_path}'\n")

                    concat_path = os.path.join(tmpdir, "concat_preview.mp4")
                    ffmpeg_service = FFmpegService()
                    ffmpeg_service.concat_videos(concat_list, concat_path)

                    if Path(concat_path).exists():
                        final_path = concat_path
                except Exception as e:
                    logger.warning(f"Outro concat for preview failed: {e}, using clip without outro")

            file_size = os.path.getsize(final_path)

            # Stream the file directly instead of reading into memory.
            # BackgroundTask cleans up the temp dir after the response finishes.
            def _iter_file():
                with open(final_path, "rb") as f:
                    while chunk := f.read(1024 * 1024):  # 1MB chunks
                        yield chunk

            return StreamingResponse(
                _iter_file(),
                media_type="video/mp4",
                headers={"Content-Length": str(file_size)},
                background=BackgroundTask(shutil.rmtree, tmpdir, ignore_errors=True),
            )

        except HTTPException:
            shutil.rmtree(tmpdir, ignore_errors=True)
            raise
        except Exception:
            shutil.rmtree(tmpdir, ignore_errors=True)
            raise

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating preview: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to generate preview"))


@router.post("/presigned-url", response_model=dict)
async def get_presigned_url(
    request_data: PresignedUrlRequest,
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """
    Generate a presigned URL for any S3 key (VOD or clip).

    Args:
        request_data: Request with s3_key field
        auth: Authentication (optional, based on config)

    Returns:
        Dict with presigned URL

    Raises:
        HTTPException: If URL generation fails
    """
    try:
        s3_key = request_data.s3_key
        if not s3_key:
            raise HTTPException(status_code=400, detail="s3_key required")

        # Scope to known prefixes to prevent arbitrary bucket access
        ALLOWED_PREFIXES = ("vods/", "clips/", "thumbnails/", "assets/")
        if not s3_key.startswith(ALLOWED_PREFIXES):
            raise HTTPException(
                status_code=403,
                detail="Access denied: key must start with a known prefix (vods/, clips/, thumbnails/, assets/)",
            )

        storage = get_storage()
        url = storage.generate_presigned_url(s3_key, expires_in=3600)

        return {"url": url}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating presigned URL: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to generate URL"))


@router.get("/jobs/{job_id}/download/links", response_model=DownloadLinksResponse)
async def download_clips(
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
    expires_in: int = Query(3600, description="URL expiration time in seconds"),
    auth: Optional[str] = Depends(verify_auth),
) -> DownloadLinksResponse:
    """
    Generate download links for all clips in a job.

    Args:
        job_id: UUID of the job
        db: Database session
        expires_in: URL expiration time in seconds (default 1 hour)
        auth: Authentication (optional, based on config)

    Returns:
        Download links for all clips

    Raises:
        HTTPException: If job not found
    """
    try:
        # Get job with clips
        result = await db.execute(
            select(Job)
            .where(Job.id == job_id)
            .options(selectinload(Job.clips))
        )
        job = result.scalars().first()

        if not job:
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

        # Generate presigned URLs for each clip
        storage = get_storage()
        download_links = []

        for clip in job.clips:
            if not clip.output_url:
                logger.warning(f"Clip {clip.id} has no output URL, skipping")
                continue

            try:
                url = storage.generate_presigned_url(clip.output_url, expires_in)
                download_links.append(
                    ClipDownloadLink(
                        clip_id=clip.id,
                        order_index=clip.order_index,
                        url=url,
                        expires_in=expires_in,
                    )
                )
            except Exception as e:
                logger.warning(f"Failed to generate URL for clip {clip.id}: {str(e)}")
                continue

        logger.info(f"Generated {len(download_links)} download links for job {job_id}")

        return DownloadLinksResponse(
            job_id=job_id,
            clips=download_links,
            expires_in=expires_in,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating download links: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to generate links"))


@router.put("/bulk/metadata", response_model=dict)
async def bulk_update_metadata(
    request: BulkMetadataUpdateRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """Update YouTube metadata for multiple clips at once."""
    try:
        # Verify all clips exist before updating any
        clip_ids = [item.clip_id for item in request.clips]
        result = await db.execute(
            select(Clip.id).where(Clip.id.in_(clip_ids))
        )
        found_ids = {row[0] for row in result.all()}
        missing = [str(cid) for cid in clip_ids if cid not in found_ids]
        if missing:
            raise HTTPException(
                status_code=404,
                detail=f"Clips not found: {missing[:5]}{'...' if len(missing) > 5 else ''}",
            )

        updated = 0
        for item in request.clips:
            update_data = {}
            if item.title is not None:
                update_data["title"] = item.title
            if item.description is not None:
                update_data["description"] = item.description
            if item.tags is not None:
                update_data["tags"] = item.tags

            if update_data:
                await db.execute(
                    update(Clip).where(Clip.id == item.clip_id).values(**update_data)
                )
                updated += 1

        await db.commit()
        return {"updated": updated, "message": f"Updated metadata for {updated} clips"}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in bulk metadata update: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to bulk update"))


@router.put("/{clip_id}/metadata", response_model=ClipResponse)
async def update_clip_metadata(
    clip_id: UUID,
    metadata: ClipMetadataUpdate,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> ClipResponse:
    """Update YouTube metadata for a clip."""
    try:
        result = await db.execute(
            select(Clip).where(Clip.id == clip_id)
        )
        clip = result.scalars().first()

        if not clip:
            raise HTTPException(status_code=404, detail=f"Clip {clip_id} not found")

        update_data = metadata.model_dump(exclude_unset=True)
        if update_data:
            await db.execute(
                update(Clip).where(Clip.id == clip_id).values(**update_data)
            )
            await db.commit()
            await db.refresh(clip)

        return ClipResponse.model_validate(clip)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating clip metadata: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Failed to update metadata"))
