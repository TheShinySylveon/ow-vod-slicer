import logging
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse, Response
from fastapi.exceptions import RequestValidationError

from app.database import create_tables
from app.config import settings
from app.api import upload, jobs, clips, feedback, youtube, settings as settings_api, analytics
from app.services.cleanup import cleanup_temp_files, sweep_stale_jobs

# Configure logging
logging.basicConfig(
    level=logging.INFO if not settings.DEBUG else logging.DEBUG,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# ── Rate limiting (server mode only — desktop is a single-user local app) ──
from app.rate_limit import limiter as _limiter_instance


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI lifespan context manager for startup and shutdown.
    """
    # Startup
    logger.info("Starting up FastAPI application")
    logger.info(f"Desktop mode: {settings.is_desktop}")
    # Mask password in database URL for safe logging
    import re
    safe_url = re.sub(r'://([^:]+):([^@]+)@', r'://\1:***@', settings.DATABASE_URL)
    logger.info(f"Database URL: {safe_url}")
    if settings.is_sqlite:
        # Extract the file path from the URL for logging.
        # Format: sqlite+aiosqlite:///C:/Users/... or sqlite+aiosqlite:///./dev.db
        db_file = settings.DATABASE_URL.replace("sqlite+aiosqlite:///", "")
        db_path_obj = Path(db_file)
        logger.info(f"SQLite database file: {db_file}")
        logger.info(f"SQLite absolute path: {db_path_obj.resolve()}")
        logger.info(f"SQLite file exists before create_tables: {db_path_obj.exists()}")

    # Create temp directory if it doesn't exist
    temp_dir = Path(settings.TEMP_DIR)
    temp_dir.mkdir(parents=True, exist_ok=True)
    logger.info(f"Temp directory ready: {settings.TEMP_DIR}")

    # Create storage directory in desktop mode
    if settings.is_desktop and settings.STORAGE_DIR:
        Path(settings.STORAGE_DIR).mkdir(parents=True, exist_ok=True)
        logger.info(f"Storage directory ready: {settings.STORAGE_DIR}")

    # Create database tables
    await create_tables()
    logger.info("Database tables created/verified")
    if settings.is_sqlite:
        db_file = settings.DATABASE_URL.replace("sqlite+aiosqlite:///", "")
        logger.info(f"SQLite file exists after create_tables: {Path(db_file).exists()}")

    # Sweep stale jobs (DETECTING/PROCESSING for too long, likely from a crash)
    try:
        stale_count = await sweep_stale_jobs(stale_hours=6)
        if stale_count > 0:
            logger.info(f"Marked {stale_count} stale jobs as ERROR on startup")
    except Exception as e:
        logger.warning(f"Stale job sweep failed: {e}")

    # Load saved API keys from DB into settings (desktop mode)
    if settings.is_desktop:
        try:
            from app.api.settings import get_anthropic_key
            from app.database import AsyncSessionLocal as async_session
            async with async_session() as db:
                saved_key = await get_anthropic_key(db)
                if saved_key and not settings.ANTHROPIC_API_KEY:
                    settings.ANTHROPIC_API_KEY = saved_key
                    logger.info("Loaded saved API key from database")
        except Exception as e:
            logger.warning(f"Failed to load saved settings: {e}")

    yield

    # Shutdown
    logger.info("Shutting down FastAPI application")

    # Shutdown desktop runner if active
    if settings.is_desktop:
        try:
            from app.workers.desktop_runner import desktop_runner
            desktop_runner.shutdown(wait=False)
            logger.info("Desktop task runner shut down")
        except Exception as e:
            logger.warning(f"Error shutting down desktop runner: {e}")

    # Cleanup temp files
    try:
        deleted = cleanup_temp_files(hours=0)  # Delete all temp files on shutdown
        logger.info(f"Cleanup complete: {deleted} temp files deleted")
    except Exception as e:
        logger.warning(f"Error during temp file cleanup: {str(e)}")


# Create FastAPI app
app = FastAPI(
    title="Overwatch VOD Slicer API",
    description="Backend API for slicing and processing Overwatch VODs",
    version="1.0.0",
    lifespan=lifespan,
)

# ── Rate limiting middleware ─────────────────────────────────────────
if not settings.is_desktop:
    try:
        from slowapi import Limiter
        from slowapi.errors import RateLimitExceeded
        from slowapi import _rate_limit_exceeded_handler

        if isinstance(_limiter_instance, Limiter):
            app.state.limiter = _limiter_instance
            app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
            logger.info("Rate limiting enabled: 120 req/min default")
    except ImportError:
        pass

# Add CORS middleware
cors_origins = [
    "http://localhost:5173",
    "http://localhost:3000",
    "http://localhost:8000",
    "http://localhost:8080",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:8000",
    "http://127.0.0.1:8080",
    "tauri://localhost",         # Tauri webview origin
    "https://tauri.localhost",   # Tauri v2 webview origin
]
if settings.DEBUG:
    # Note: wildcard CORS is intentionally NOT added in server debug mode.
    # Use the explicit localhost origins above for local development.
    # Desktop mode handles its own wildcard below.
    pass
# In desktop mode, only the Tauri webview (and any EXTRA_ALLOWED_ORIGINS, such
# as the Vite dev server) may make cross-origin requests. Any other website
# open in the user's browser must not be able to drive the local API.
if settings.is_desktop:
    from app.security import allowed_origins

    cors_origins = sorted(allowed_origins())

# In desktop mode there are no cookies/auth, so credentials stay off.
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=not settings.is_desktop,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Added last so it runs first: reject DNS-rebinding Hosts and foreign Origins
# before CORS or any route sees the request.
if settings.is_desktop:
    from app.security import DesktopRequestGuard

    app.add_middleware(DesktopRequestGuard, port=settings.BACKEND_PORT, origins=allowed_origins())

# Include routers
app.include_router(upload.router, prefix=settings.API_PREFIX, tags=["upload"])
app.include_router(jobs.router, prefix=settings.API_PREFIX, tags=["jobs"])
app.include_router(clips.router, prefix=settings.API_PREFIX, tags=["clips"])
app.include_router(feedback.router, prefix=settings.API_PREFIX, tags=["feedback"])
app.include_router(youtube.router, prefix=settings.API_PREFIX, tags=["youtube"])
app.include_router(settings_api.router, prefix=f"{settings.API_PREFIX}/settings", tags=["settings"])
app.include_router(analytics.router, prefix=settings.API_PREFIX, tags=["analytics"])


# ── Desktop mode: local file serving ─────────────────────────────────
# In desktop mode, files are stored on the local filesystem instead of S3.
# The LocalStorageService generates URLs pointing to these endpoints.

if settings.is_desktop:
    import urllib.parse
    import mimetypes
    from starlette.responses import StreamingResponse

    @app.get("/api/storage/files/{encoded_key:path}")
    async def serve_local_file(encoded_key: str, request: Request):
        """Serve a file from local storage with HTTP range request support.

        Range requests are essential for HTML5 video seeking — without them,
        the browser downloads the entire file before it can play and
        video.currentTime = X silently fails (snaps back to 0).
        """
        from app.services.local_storage import safe_storage_path
        from app.services.storage_factory import StorageException

        key = urllib.parse.unquote(encoded_key)
        try:
            file_path = safe_storage_path(Path(settings.STORAGE_DIR), key)
        except StorageException:
            return JSONResponse(status_code=400, content={"detail": "Invalid file path"})

        if not file_path.exists():
            return JSONResponse(status_code=404, content={"detail": f"File not found: {key}"})

        file_size = file_path.stat().st_size
        content_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"

        # Parse Range header: "bytes=START-END" or "bytes=START-"
        range_header = request.headers.get("range")
        if range_header:
            range_spec = range_header.replace("bytes=", "").strip()
            parts = range_spec.split("-")
            try:
                start = int(parts[0]) if parts[0] else 0
                end = int(parts[1]) if parts[1] else file_size - 1
            except (ValueError, IndexError):
                return JSONResponse(status_code=400, content={"detail": "Malformed Range header"})
            end = min(end, file_size - 1)
            start = max(start, 0)
            if start >= file_size or start > end:
                return Response(
                    status_code=416,
                    headers={
                        "Content-Range": f"bytes */{file_size}",
                    },
                )
            content_length = end - start + 1

            def iter_range():
                chunk_size = 1024 * 1024  # 1MB chunks
                with open(file_path, "rb") as f:
                    f.seek(start)
                    remaining = content_length
                    while remaining > 0:
                        read_size = min(chunk_size, remaining)
                        data = f.read(read_size)
                        if not data:
                            break
                        remaining -= len(data)
                        yield data

            return StreamingResponse(
                iter_range(),
                status_code=206,
                media_type=content_type,
                headers={
                    "Content-Range": f"bytes {start}-{end}/{file_size}",
                    "Accept-Ranges": "bytes",
                    "Content-Length": str(content_length),
                },
            )

        # No Range header — serve full file with Accept-Ranges so the
        # browser knows it can make range requests for seeking.
        return FileResponse(
            path=str(file_path),
            media_type=content_type,
            filename=file_path.name,
            headers={"Accept-Ranges": "bytes"},
        )

    @app.put("/api/storage/multipart/{upload_id}/part/{part_number}")
    async def receive_multipart_part(upload_id: str, part_number: int, request: Request):
        """Receive a single part of a multipart upload (replaces S3 presigned part URLs)."""
        from app.services.storage_factory import StorageException, get_storage
        storage = get_storage()

        # Parts are PART_SIZE bytes (the last one smaller); refuse anything
        # bigger instead of buffering an unbounded body in memory.
        max_bytes = settings.UPLOAD_PART_SIZE_MB * 1024 * 1024
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > max_bytes:
            return JSONResponse(status_code=413, content={"detail": "Upload part too large"})
        chunks, received = [], 0
        async for chunk in request.stream():
            received += len(chunk)
            if received > max_bytes:
                return JSONResponse(status_code=413, content={"detail": "Upload part too large"})
            chunks.append(chunk)
        body = b"".join(chunks)

        try:
            etag = storage.save_multipart_part(upload_id, part_number, body)
        except StorageException as e:
            return JSONResponse(status_code=400, content={"detail": str(e)})

        return JSONResponse(
            content={"etag": etag},
            headers={"ETag": etag},
        )

    @app.get("/api/desktop/info")
    async def desktop_info():
        """Return desktop mode configuration and queue status for the frontend."""
        from app.workers.desktop_runner import desktop_runner

        return {
            "desktop_mode": True,
            "storage_dir": str(settings.STORAGE_DIR),
            "database": "sqlite" if settings.is_sqlite else "postgresql",
            "version": "1.0.0",
            "queue": desktop_runner.get_queue_info(),
        }


# Exception handlers
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Handle validation errors with proper response."""
    return JSONResponse(
        status_code=422,
        content={
            "detail": "Validation error",
            "errors": exc.errors(),
        },
    )


@app.exception_handler(404)
async def not_found_handler(request: Request, exc: Exception):
    """Handle 404 errors."""
    return JSONResponse(
        status_code=404,
        content={
            "detail": "Not found",
        },
    )


@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    """Handle general exceptions."""
    logger.error(f"Unhandled exception: {str(exc)}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error",
        },
    )


@app.get("/health")
async def health_check() -> dict:
    """
    Health check endpoint.

    Returns:
        Status dict
    """
    return {
        "status": "ok",
        "service": "ow-vod-slicer-backend",
        "desktop_mode": settings.is_desktop,
    }


@app.get("/health/deep")
async def deep_health_check() -> dict:
    """Deep health check — verifies DB, Redis, and storage connectivity.

    Returns a component-level status map. Overall status is "ok" only
    when ALL components are healthy.
    """
    import time as _time
    components: dict = {}

    # ── Database ──
    try:
        t0 = _time.monotonic()
        from app.database import AsyncSessionLocal
        async with AsyncSessionLocal() as session:
            from sqlalchemy import text
            await session.execute(text("SELECT 1"))
        components["database"] = {
            "status": "ok",
            "latency_ms": round((_time.monotonic() - t0) * 1000, 1),
        }
    except Exception as e:
        components["database"] = {"status": "error", "detail": str(e)}

    # ── Redis (server mode only) ──
    if not settings.is_desktop:
        try:
            t0 = _time.monotonic()
            import redis as _redis
            r = _redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=3)
            r.ping()
            r.close()
            components["redis"] = {
                "status": "ok",
                "latency_ms": round((_time.monotonic() - t0) * 1000, 1),
            }
        except Exception as e:
            components["redis"] = {"status": "error", "detail": str(e)}

    # ── Storage ──
    try:
        t0 = _time.monotonic()
        from app.services.storage_factory import get_storage
        storage = get_storage()
        # list_files with a nonexistent prefix is the cheapest read-only probe
        storage.list_files(prefix="__health_check_probe__")
        components["storage"] = {
            "status": "ok",
            "latency_ms": round((_time.monotonic() - t0) * 1000, 1),
        }
    except Exception as e:
        components["storage"] = {"status": "error", "detail": str(e)}

    all_ok = all(c.get("status") == "ok" for c in components.values())
    return {
        "status": "ok" if all_ok else "degraded",
        "service": "ow-vod-slicer-backend",
        "desktop_mode": settings.is_desktop,
        "components": components,
    }


@app.get("/")
async def root() -> dict:
    """
    Root endpoint.

    Returns:
        API info
    """
    return {
        "message": "Overwatch VOD Slicer API",
        "version": "1.0.0",
        "desktop_mode": settings.is_desktop,
        "docs": "/docs",
        "redoc": "/redoc",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host="127.0.0.1" if settings.is_desktop else "0.0.0.0",
        port=settings.BACKEND_PORT,
        reload=settings.DEBUG and not settings.is_desktop,
    )
