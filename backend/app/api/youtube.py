"""YouTube integration API endpoints.

Handles:
  - OAuth2 flow (connect, callback, disconnect)
  - Upload status checking
  - Bulk upload triggering
"""

import json
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from typing import Literal, Optional, List
from uuid import UUID

from app.database import get_db
from app.models import Job, Clip, ClipStatus, AppSetting
from app.config import settings
from app.services.crypto import encrypt_value, decrypt_value
from app.services.youtube import (
    get_authorization_url,
    exchange_code_for_token,
    check_auth_configured,
    check_auth_configured_async,
    TOKEN_KEY,
    CREDENTIALS_KEY,
)
from app.workers.task_dispatch import dispatch_task
from app.auth import verify_auth
from app.rate_limit import limiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/youtube", tags=["youtube"])


# ── Schemas ──────────────────────────────────────────────────────────

class YouTubeStatusResponse(BaseModel):
    connected: bool
    configured: bool
    channel_name: Optional[str] = None


Privacy = Literal["unlisted", "private", "public"]


class UploadRequest(BaseModel):
    privacy: Optional[Privacy] = None


class BatchUploadRequest(BaseModel):
    job_ids: List[str] = Field(..., max_length=50)
    privacy: Optional[Privacy] = None


class UploadStatusResponse(BaseModel):
    clip_id: UUID
    order_index: int
    title: Optional[str] = None
    youtube_upload_status: Optional[str] = None
    youtube_video_id: Optional[str] = None
    youtube_video_url: Optional[str] = None
    youtube_upload_error: Optional[str] = None


class BulkUploadStatusResponse(BaseModel):
    job_id: UUID
    total: int
    uploaded: int
    uploading: int
    pending: int
    errors: int
    clips: List[UploadStatusResponse]


# ── Setup Endpoints (in-app credential configuration) ────────────────

class YouTubeSetupRequest(BaseModel):
    client_id: str
    client_secret: str


class YouTubeSetupStatusResponse(BaseModel):
    configured: bool
    has_client_id: bool


@router.get("/setup-status", response_model=YouTubeSetupStatusResponse)
async def youtube_setup_status(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> YouTubeSetupStatusResponse:
    """Check if YouTube API credentials have been saved via the setup wizard."""
    # Check DB first
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == CREDENTIALS_KEY)
    )
    db_creds = result.scalars().first()

    if db_creds:
        data = json.loads(decrypt_value(db_creds.value))
        return YouTubeSetupStatusResponse(
            configured=bool(data.get("client_id") and data.get("client_secret")),
            has_client_id=bool(data.get("client_id")),
        )

    # Fall back to env vars
    from app.config import settings as cfg
    return YouTubeSetupStatusResponse(
        configured=bool(cfg.GOOGLE_CLIENT_ID and cfg.GOOGLE_CLIENT_SECRET),
        has_client_id=bool(cfg.GOOGLE_CLIENT_ID),
    )


@router.post("/setup")
@limiter.limit("5/minute")
async def youtube_setup(
    request: Request,
    req: YouTubeSetupRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Save YouTube API credentials from the setup wizard.

    This stores client_id and client_secret in the database so
    users don't have to touch config files.
    """
    if not req.client_id.strip() or not req.client_secret.strip():
        raise HTTPException(status_code=400, detail="Both Client ID and Client Secret are required.")

    creds_data = encrypt_value(json.dumps({
        "client_id": req.client_id.strip(),
        "client_secret": req.client_secret.strip(),
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
    }))

    # Upsert
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == CREDENTIALS_KEY)
    )
    existing = result.scalars().first()

    if existing:
        existing.value = creds_data
    else:
        db.add(AppSetting(key=CREDENTIALS_KEY, value=creds_data))

    # If credentials changed, disconnect the old OAuth token since it won't work
    await db.execute(
        select(AppSetting).where(AppSetting.key == TOKEN_KEY)
    )
    old_token = (await db.execute(
        select(AppSetting).where(AppSetting.key == TOKEN_KEY)
    )).scalars().first()
    if old_token:
        from sqlalchemy import delete as sa_delete
        await db.execute(sa_delete(AppSetting).where(AppSetting.key == TOKEN_KEY))

    await db.commit()

    logger.info("YouTube API credentials saved via setup wizard")
    return {"message": "YouTube credentials saved! You can now connect your YouTube account."}


@router.post("/setup/remove")
async def youtube_remove_setup(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Remove saved YouTube API credentials and disconnect."""
    from sqlalchemy import delete as sa_delete
    await db.execute(sa_delete(AppSetting).where(
        AppSetting.key.in_([CREDENTIALS_KEY, TOKEN_KEY])
    ))
    await db.commit()
    logger.info("YouTube API credentials and token removed")
    return {"message": "YouTube setup removed."}


# ── OAuth Endpoints ──────────────────────────────────────────────────

@router.get("/status", response_model=YouTubeStatusResponse)
async def youtube_status(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> YouTubeStatusResponse:
    """Check if YouTube is connected and ready for uploads."""
    configured = await check_auth_configured_async(db)

    if not configured:
        return YouTubeStatusResponse(connected=False, configured=False)

    # Check if we have a stored token
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == TOKEN_KEY)
    )
    token_setting = result.scalars().first()
    connected = token_setting is not None

    return YouTubeStatusResponse(connected=connected, configured=configured)


@router.get("/connect")
@limiter.limit("5/minute")
async def youtube_connect(
    request: Request,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Start the YouTube OAuth flow. Redirects to Google consent screen."""
    if not await check_auth_configured_async(db):
        raise HTTPException(
            status_code=400,
            detail="YouTube isn't set up yet. Click 'Set Up YouTube' to get started.",
        )

    auth_url, state = get_authorization_url()

    # Persist the state token so the callback can verify it (CSRF protection).
    # Stored as an AppSetting with a short-lived key.
    from app.services.crypto import encrypt_value
    oauth_state_key = "youtube_oauth_state"
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == oauth_state_key)
    )
    existing = result.scalars().first()
    if existing:
        existing.value = encrypt_value(state)
    else:
        db.add(AppSetting(key=oauth_state_key, value=encrypt_value(state)))
    await db.commit()

    return {"auth_url": auth_url}


@router.get("/callback")
async def youtube_callback(
    code: str = Query(..., description="OAuth authorization code from Google"),
    state: Optional[str] = Query(None, description="OAuth state for CSRF verification"),
    db: AsyncSession = Depends(get_db),
):
    """OAuth callback — exchange code for token and store it."""
    try:
        # Verify CSRF state token
        from app.services.crypto import decrypt_value
        oauth_state_key = "youtube_oauth_state"
        state_result = await db.execute(
            select(AppSetting).where(AppSetting.key == oauth_state_key)
        )
        stored_state_row = state_result.scalars().first()
        if stored_state_row:
            stored_state = decrypt_value(stored_state_row.value)
            # Clean up the one-time state token
            from sqlalchemy import delete as sa_delete_stmt
            await db.execute(sa_delete_stmt(AppSetting).where(AppSetting.key == oauth_state_key))
            await db.commit()

            if not state or state != stored_state:
                logger.warning(f"YouTube OAuth state mismatch (CSRF protection)")
                return RedirectResponse(url="/?youtube_error=csrf")
        else:
            # No stored state — reject the callback to prevent CSRF
            logger.warning("No stored OAuth state found — rejecting callback (possible CSRF)")
            return RedirectResponse(url="/?youtube_error=csrf")
        token_data = exchange_code_for_token(code)

        # Upsert the token into app_settings
        result = await db.execute(
            select(AppSetting).where(AppSetting.key == TOKEN_KEY)
        )
        existing = result.scalars().first()

        if existing:
            existing.value = encrypt_value(json.dumps(token_data))
        else:
            db.add(AppSetting(key=TOKEN_KEY, value=encrypt_value(json.dumps(token_data))))

        await db.commit()
        logger.info("YouTube OAuth token stored successfully")

        # Redirect back to the app's clips page with success indicator
        return RedirectResponse(url="/?youtube_connected=true")

    except Exception as e:
        logger.error(f"YouTube OAuth callback failed: {e}", exc_info=True)
        return RedirectResponse(url="/?youtube_error=true")


@router.post("/disconnect")
async def youtube_disconnect(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Disconnect YouTube by removing stored OAuth token."""
    from sqlalchemy import delete as sa_delete
    await db.execute(sa_delete(AppSetting).where(AppSetting.key == TOKEN_KEY))
    await db.commit()
    logger.info("YouTube OAuth token removed")
    return {"message": "YouTube disconnected"}


# ── Upload Endpoints ─────────────────────────────────────────────────

@router.post("/{job_id}/upload-all", response_model=dict)
@limiter.limit("10/minute")
async def upload_all_clips(
    request: Request,
    job_id: UUID,
    req: UploadRequest = None,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """Trigger bulk upload of all processed clips to YouTube.

    This enqueues a Celery task that uploads each clip sequentially.
    """
    # Verify YouTube is connected
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == TOKEN_KEY)
    )
    token_setting = result.scalars().first()
    if not token_setting:
        raise HTTPException(status_code=400, detail="YouTube not connected. Please connect first.")

    # Verify job exists and has clips
    result = await db.execute(
        select(Job).where(Job.id == job_id).options(selectinload(Job.clips))
    )
    job = result.scalars().first()
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    done_clips = [c for c in job.clips if c.status == ClipStatus.DONE and c.output_url]
    if not done_clips:
        raise HTTPException(status_code=400, detail="No processed clips available to upload")

    # Mark all clips as pending upload
    for clip in done_clips:
        clip.youtube_upload_status = "pending"
        clip.youtube_upload_error = None
    await db.commit()

    privacy = req.privacy if req and req.privacy else settings.YOUTUBE_DEFAULT_PRIVACY

    # Enqueue Celery task
    dispatch_task(
        "app.workers.youtube_upload.upload_job_clips",
        args=(str(job_id), privacy),
        queue="detection",  # Reuse detection queue
    )

    logger.info(f"Enqueued YouTube upload for job {job_id}: {len(done_clips)} clips")

    return {
        "message": f"Upload started for {len(done_clips)} clips",
        "job_id": str(job_id),
        "clips_queued": len(done_clips),
    }


@router.get("/{job_id}/upload-status", response_model=BulkUploadStatusResponse)
async def get_upload_status(
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> BulkUploadStatusResponse:
    """Get YouTube upload status for all clips in a job."""
    result = await db.execute(
        select(Job).where(Job.id == job_id).options(selectinload(Job.clips))
    )
    job = result.scalars().first()
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    clips = sorted(job.clips, key=lambda c: c.order_index)

    clip_statuses = []
    counts = {"uploaded": 0, "uploading": 0, "pending": 0, "errors": 0}

    for clip in clips:
        yt_status = clip.youtube_upload_status
        if yt_status == "done":
            counts["uploaded"] += 1
        elif yt_status == "uploading":
            counts["uploading"] += 1
        elif yt_status == "pending":
            counts["pending"] += 1
        elif yt_status == "error":
            counts["errors"] += 1

        video_url = None
        if clip.youtube_video_id:
            video_url = f"https://www.youtube.com/watch?v={clip.youtube_video_id}"

        clip_statuses.append(UploadStatusResponse(
            clip_id=clip.id,
            order_index=clip.order_index,
            title=clip.title or clip.ai_title,
            youtube_upload_status=yt_status,
            youtube_video_id=clip.youtube_video_id,
            youtube_video_url=video_url,
            youtube_upload_error=clip.youtube_upload_error,
        ))

    return BulkUploadStatusResponse(
        job_id=job_id,
        total=len(clips),
        uploaded=counts["uploaded"],
        uploading=counts["uploading"],
        pending=counts["pending"],
        errors=counts["errors"],
        clips=clip_statuses,
    )


# ── Batch Upload Endpoints (cross-job) ──────────────────────────────

@router.post("/batch-upload", response_model=dict, status_code=202)
@limiter.limit("5/minute")
async def batch_upload_clips(
    request: Request,
    req: BatchUploadRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> dict:
    """Trigger YouTube upload across multiple jobs at once.

    Dispatches one upload_job_clips Celery task per job (the existing
    worker handles each job's clips sequentially). Jobs without any
    DONE clips are silently skipped.
    """
    # Verify YouTube is connected
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == TOKEN_KEY)
    )
    token_setting = result.scalars().first()
    if not token_setting:
        raise HTTPException(status_code=400, detail="YouTube not connected. Please connect first.")

    if not req.job_ids:
        raise HTTPException(status_code=400, detail="No job IDs provided")

    privacy = req.privacy or settings.YOUTUBE_DEFAULT_PRIVACY
    started = 0
    skipped = 0
    errors = []

    for jid_str in req.job_ids:
        try:
            jid = UUID(jid_str)
        except ValueError:
            errors.append({"job_id": jid_str, "error": "Invalid UUID"})
            continue

        result = await db.execute(
            select(Job).where(Job.id == jid).options(selectinload(Job.clips))
        )
        job = result.scalars().first()

        if not job:
            errors.append({"job_id": jid_str, "error": "Job not found"})
            continue

        done_clips = [c for c in job.clips if c.status == ClipStatus.DONE and c.output_url]
        if not done_clips:
            skipped += 1
            continue

        # Mark clips as pending upload
        for clip in done_clips:
            clip.youtube_upload_status = "pending"
            clip.youtube_upload_error = None

        dispatch_task(
            "app.workers.youtube_upload.upload_job_clips",
            args=(jid_str, privacy),
            queue="detection",
        )
        started += 1

    await db.commit()

    total_msg = f"Upload started for {started} job{'s' if started != 1 else ''}"
    if skipped:
        total_msg += f", {skipped} skipped (no ready clips)"

    logger.info(f"Batch YouTube upload: started={started}, skipped={skipped}, errors={len(errors)}")

    return {
        "message": total_msg,
        "started": started,
        "skipped": skipped,
        "errors": errors,
    }


class BatchUploadStatusResponse(BaseModel):
    jobs: List[BulkUploadStatusResponse]
    total_uploaded: int
    total_uploading: int
    total_pending: int
    total_errors: int
    all_done: bool


@router.post("/batch-upload-status", response_model=BatchUploadStatusResponse)
async def batch_upload_status(
    req: BatchUploadRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> BatchUploadStatusResponse:
    """Get aggregated YouTube upload status across multiple jobs.

    Accepts a list of job_ids (reuses BatchUploadRequest schema).
    Returns per-job status plus aggregate totals.
    """
    job_statuses = []
    agg = {"uploaded": 0, "uploading": 0, "pending": 0, "errors": 0}

    for jid_str in (req.job_ids or []):
        try:
            jid = UUID(jid_str)
        except ValueError:
            continue

        result = await db.execute(
            select(Job).where(Job.id == jid).options(selectinload(Job.clips))
        )
        job = result.scalars().first()
        if not job:
            continue

        clips = sorted(job.clips, key=lambda c: c.order_index)
        counts = {"uploaded": 0, "uploading": 0, "pending": 0, "errors": 0}
        clip_statuses = []

        for clip in clips:
            yt_status = clip.youtube_upload_status
            if yt_status == "done":
                counts["uploaded"] += 1
            elif yt_status == "uploading":
                counts["uploading"] += 1
            elif yt_status == "pending":
                counts["pending"] += 1
            elif yt_status == "error":
                counts["errors"] += 1

            video_url = None
            if clip.youtube_video_id:
                video_url = f"https://www.youtube.com/watch?v={clip.youtube_video_id}"

            clip_statuses.append(UploadStatusResponse(
                clip_id=clip.id,
                order_index=clip.order_index,
                title=clip.title or clip.ai_title,
                youtube_upload_status=yt_status,
                youtube_video_id=clip.youtube_video_id,
                youtube_video_url=video_url,
                youtube_upload_error=clip.youtube_upload_error,
            ))

        job_statuses.append(BulkUploadStatusResponse(
            job_id=jid,
            total=len(clips),
            uploaded=counts["uploaded"],
            uploading=counts["uploading"],
            pending=counts["pending"],
            errors=counts["errors"],
            clips=clip_statuses,
        ))

        for k in agg:
            agg[k] += counts[k]

    all_done = (agg["uploading"] + agg["pending"]) == 0 and (agg["uploaded"] + agg["errors"]) > 0

    return BatchUploadStatusResponse(
        jobs=job_statuses,
        total_uploaded=agg["uploaded"],
        total_uploading=agg["uploading"],
        total_pending=agg["pending"],
        total_errors=agg["errors"],
        all_done=all_done,
    )
