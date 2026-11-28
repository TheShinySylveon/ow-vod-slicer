"""Upload API endpoints.

VOD uploads use S3 multipart upload via presigned URLs so the browser
uploads directly to MinIO through the nginx /s3/ proxy, keeping
multi-GB files completely out of the backend process:

  1. POST /upload/init-vod      → create Job + S3 multipart upload + presigned part URLs
  2. Browser PUTs each 100 MB part to its presigned URL (via nginx → MinIO)
  3. POST /upload/confirm-vod   → complete multipart upload, verify object, mark job ready

Outro uploads are small and go through the backend normally.
"""

import logging
import math
from fastapi import APIRouter, UploadFile, File, Depends, HTTPException, Request
from starlette.formparsers import MultiPartParser
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import Optional
from pydantic import BaseModel
import uuid

from app.database import get_db
from app.models import Job, JobStatus
from app.schemas import OutroUploadResponse
from app.services.storage_factory import get_storage
from app.config import settings
from app.auth import verify_auth
from app.errors import safe_error_detail
from app.rate_limit import limiter

logger = logging.getLogger(__name__)

# Still needed for the outro endpoint (small files through the backend)
MultiPartParser.max_file_size = 1 * 1024 * 1024 * 1024  # 1 GB for outros

router = APIRouter(prefix="/upload", tags=["upload"])

# Each part is N MB (S3 minimum is 5 MB, maximum 5 GB)
PART_SIZE = settings.UPLOAD_PART_SIZE_MB * 1024 * 1024

# Allowed video MIME types and file extensions
ALLOWED_VIDEO_TYPES = {
    "video/mp4", "video/x-matroska", "video/webm", "video/mpeg",
    "video/quicktime", "video/x-msvideo", "video/x-flv",
    "video/mp2t", "video/3gpp", "application/octet-stream",
}
ALLOWED_VIDEO_EXTENSIONS = {
    "mp4", "mkv", "webm", "mpeg", "mpg", "mov", "avi", "flv", "ts", "m4v", "3gp",
}


def _validate_storage_key(key: str) -> None:
    """Reject storage keys that could cause path traversal or injection.

    Defense-in-depth: LocalStorageService already does a .resolve() check,
    but catching bad input at the API boundary is cleaner.
    """
    if ".." in key or key.startswith("/") or "\x00" in key:
        raise HTTPException(status_code=400, detail="Invalid filename characters")


# ── Request / Response models ────────────────────────────────────────────


class InitVodRequest(BaseModel):
    filename: str
    file_size: int
    content_type: str = "video/mp4"


class PartUrl(BaseModel):
    part_number: int
    url: str


class InitVodResponse(BaseModel):
    job_id: uuid.UUID
    upload_id: str
    s3_key: str
    part_urls: list[PartUrl]
    part_size: int


class CompletedPart(BaseModel):
    part_number: int
    etag: str


class ConfirmVodRequest(BaseModel):
    job_id: uuid.UUID
    s3_key: str
    upload_id: str
    parts: list[CompletedPart]


class ConfirmVodResponse(BaseModel):
    job_id: uuid.UUID
    vod_url: str
    message: str


# ── VOD: multipart presigned-URL flow ────────────────────────────────────


@router.post("/init-vod", response_model=InitVodResponse, status_code=201)
@limiter.limit("10/minute")
async def init_vod_upload(
    request: Request,
    body: InitVodRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> InitVodResponse:
    """Create a job, start an S3 multipart upload, and return presigned
    URLs for each part.  The browser uploads each 100 MB chunk directly
    to MinIO via the nginx /s3/ proxy."""
    # Validate file size
    max_size = settings.UPLOAD_MAX_SIZE_GB * 1024 * 1024 * 1024
    if body.file_size > max_size:
        raise HTTPException(
            status_code=400,
            detail=f"File size exceeds {settings.UPLOAD_MAX_SIZE_GB} GB limit",
        )
    if body.file_size <= 0:
        raise HTTPException(status_code=400, detail="Invalid file size")

    # Validate content type
    if body.content_type not in ALLOWED_VIDEO_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported content type: {body.content_type}. Allowed: video/mp4, video/x-matroska, video/webm, etc.",
        )

    # Validate file extension
    file_ext = body.filename.rsplit(".", 1)[-1].lower() if "." in body.filename else ""
    if file_ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file extension: .{file_ext}. Allowed: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}",
        )

    try:
        job_id = uuid.uuid4()
        s3_key = f"vods/{job_id}.{file_ext}"
        _validate_storage_key(s3_key)

        storage = get_storage()

        # Create the S3 multipart upload
        upload_id = storage.create_multipart_upload(
            s3_key, content_type=body.content_type
        )

        # Generate presigned URLs for each part (24h expiry for slow connections)
        num_parts = max(1, math.ceil(body.file_size / PART_SIZE))
        part_urls = storage.generate_presigned_part_urls(
            s3_key, upload_id, num_parts, expires_in=86400
        )

        # In server mode, rewrite URLs: internal minio:9000 → nginx /s3/ proxy
        # In desktop mode, LocalStorageService already returns direct backend URLs
        if not settings.is_desktop:
            for p in part_urls:
                p["url"] = p["url"].replace(settings.S3_ENDPOINT, "/s3", 1)

        # Create job record in UPLOADING state
        job = Job(
            id=job_id,
            vod_filename=body.filename,
            vod_url=s3_key,
            status=JobStatus.UPLOADING,
        )
        db.add(job)
        await db.commit()

        logger.info(
            f"Init multipart upload: job={job_id}, key={s3_key}, "
            f"parts={num_parts}, upload_id={upload_id}"
        )

        return InitVodResponse(
            job_id=job_id,
            upload_id=upload_id,
            s3_key=s3_key,
            part_urls=[PartUrl(**p) for p in part_urls],
            part_size=PART_SIZE,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error initializing VOD upload: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Upload initialization failed")


@router.post("/confirm-vod", response_model=ConfirmVodResponse)
async def confirm_vod_upload(
    body: ConfirmVodRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> ConfirmVodResponse:
    """Complete the S3 multipart upload and transition the job to DETECTING."""
    try:
        # Validate the user-supplied key (defense-in-depth)
        _validate_storage_key(body.s3_key)

        # Look up the job
        result = await db.execute(select(Job).where(Job.id == body.job_id))
        job = result.scalar_one_or_none()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")

        # Idempotency: if already confirmed, return success
        if job.status != JobStatus.UPLOADING:
            return ConfirmVodResponse(
                job_id=job.id,
                vod_url=body.s3_key,
                message="Upload already confirmed",
            )

        # Validate parts
        if not body.parts:
            raise HTTPException(status_code=400, detail="No parts uploaded")

        storage = get_storage()

        # Complete the multipart upload
        storage.complete_multipart_upload(
            body.s3_key,
            body.upload_id,
            [{"part_number": p.part_number, "etag": p.etag} for p in body.parts],
        )

        # Verify the assembled object exists
        if not storage.file_exists(body.s3_key):
            raise HTTPException(
                status_code=400,
                detail="VOD file not found after multipart completion.",
            )

        # Keep job in UPLOADING — the /detect endpoint transitions to DETECTING
        # (confirm-vod just means the file is ready, not that detection has started)
        job.status = JobStatus.UPLOADING
        await db.commit()
        await db.refresh(job)

        file_size = storage.get_file_size(body.s3_key)
        logger.info(
            f"Confirmed VOD upload: job={job.id}, key={body.s3_key}, "
            f"size={file_size / 1024 / 1024:.1f} MB"
        )

        return ConfirmVodResponse(
            job_id=job.id,
            vod_url=body.s3_key,
            message=f"VOD '{job.vod_filename}' upload confirmed",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error confirming VOD upload: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Upload confirmation failed")


# ── Abort: cleanup failed multipart uploads ──────────────────────────────


class AbortVodRequest(BaseModel):
    s3_key: str
    upload_id: str


@router.post("/abort-vod", status_code=200)
async def abort_vod_upload(
    body: AbortVodRequest,
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """Abort a multipart upload (called by frontend on upload failure)."""
    try:
        _validate_storage_key(body.s3_key)
        storage = get_storage()
        storage.abort_multipart_upload(body.s3_key, body.upload_id)
        logger.info(f"Aborted multipart upload: {body.upload_id} for {body.s3_key}")
        return {"status": "aborted"}
    except Exception as e:
        logger.error(f"Error aborting upload {body.upload_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to abort upload")


# ── Outro: traditional upload (small files) ──────────────────────────────


@router.post("/outro", response_model=OutroUploadResponse, status_code=201)
async def upload_outro(
    file: UploadFile = File(...),
    auth: Optional[str] = Depends(verify_auth),
) -> OutroUploadResponse:
    """Upload an outro video (small file, goes through the backend)."""
    try:
        logger.info(f"Uploading outro: {file.filename} (size: {file.size})")

        file_ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
        if file_ext not in ALLOWED_VIDEO_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file extension: .{file_ext}",
            )
        s3_key = f"assets/outro.{file_ext}"
        _validate_storage_key(s3_key)

        await file.seek(0)
        storage = get_storage()
        storage.upload_file(
            file.file,
            s3_key,
            content_type=file.content_type or "video/mp4",
        )

        file_mb = (file.size or 0) / 1024 / 1024
        logger.info(f"Uploaded outro to {s3_key} ({file_mb:.1f} MB)")

        return OutroUploadResponse(
            outro_url=s3_key,
            message=f"Outro '{file.filename}' uploaded successfully",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error uploading outro: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=safe_error_detail(e, "Upload failed"))
