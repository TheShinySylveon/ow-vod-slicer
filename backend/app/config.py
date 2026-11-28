from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    # ── Desktop mode ──────────────────────────────────────────────────
    # When DESKTOP_MODE=true, the app uses SQLite, local filesystem
    # storage, and a built-in task runner instead of PostgreSQL, S3, Redis,
    # and Celery.  Tauri sets this env var when launching the backend.
    DESKTOP_MODE: bool = False

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://user:password@localhost/ow_vod_slicer"

    # Redis (not used in desktop mode)
    REDIS_URL: str = "redis://localhost:6379"

    # S3/DigitalOcean Spaces (not used in desktop mode)
    S3_ENDPOINT: str = "https://nyc3.digitaloceanspaces.com"
    S3_PUBLIC_ENDPOINT: str = ""  # Browser-accessible URL (e.g. http://localhost:9000 for local Docker)
    S3_ACCESS_KEY: str = ""
    S3_SECRET_KEY: str = ""
    S3_BUCKET: str = "ow-vod-slicer"
    S3_REGION: str = "nyc3"

    # Local storage (desktop mode only)
    STORAGE_DIR: str = ""  # Set by Tauri, e.g. ~/AppData/Local/OW VOD Slicer/storage
    BACKEND_PORT: int = 8000  # Set by Tauri to the dynamically picked port
    DESKTOP_MAX_WORKERS: int = 2  # Max concurrent background tasks in desktop mode

    # Upload settings
    UPLOAD_MAX_SIZE_GB: int = 25

    # Detection settings
    DETECTION_FPS: float = 1.0
    DETECTION_CONFIDENCE: float = 0.8
    # Detection mode: "claude_direct" (accurate, higher cost) or "scene_change" (fast, lower cost)
    DETECTION_MODE: str = "claude_direct"
    # Sampling interval in seconds for claude_direct mode (coarse pass)
    # 10s ensures victory/defeat screens (~5s visible) are reliably captured
    DETECTION_SAMPLE_INTERVAL: float = 10.0
    # Dense sampling interval for boundary refinement
    DETECTION_DENSE_INTERVAL: float = 3.0
    # Dense sampling window (seconds before/after boundary)
    DETECTION_DENSE_WINDOW: float = 45.0
    # Claude model for frame classification
    CLAUDE_MODEL: str = "claude-sonnet-4-20250514"
    # Cheap model for initial triage pass (set to empty to disable two-pass)
    CLAUDE_TRIAGE_MODEL: str = "claude-haiku-4-20250514"
    # Enable two-pass classification: cheap Haiku pass + Sonnet refinement
    DETECTION_TWO_PASS: bool = True
    # Max images per Claude API call
    CLAUDE_BATCH_SIZE: int = 20
    # Concurrent Claude API calls (keep conservative for rate limits)
    CLAUDE_CONCURRENT_CALLS: int = 3
    # Minimum game duration (seconds) — OW2 rounds are rarely shorter
    DETECTION_MIN_GAME_DURATION: float = 120.0
    # Maximum game duration (seconds) — games longer get flagged
    DETECTION_MAX_GAME_DURATION: float = 1800.0
    # Games longer than this (seconds) get scanned for missed splits
    DETECTION_SPLIT_THRESHOLD: float = 720.0
    # Interval (seconds) for sampling during split scans
    DETECTION_SPLIT_INTERVAL: float = 5.0

    # Feedback / calibration decay
    FEEDBACK_DECAY_HORIZON_DAYS: int = 180   # corrections older than this are half-weighted
    FEEDBACK_FRESH_WINDOW_DAYS: int = 30     # corrections within this window get full weight

    # FFmpeg subprocess timeouts (seconds)
    FFMPEG_TIMEOUT: int = 3600
    FFPROBE_TIMEOUT: int = 60

    # Analysis
    ANALYSIS_FRAMES_PER_CLIP: int = 3  # key frames extracted per clip for Claude analysis

    # Upload
    UPLOAD_PART_SIZE_MB: int = 100  # multipart upload part size in MB

    # Celery (not used in desktop mode)
    CELERY_BROKER_URL: Optional[str] = None
    CELERY_RESULT_BACKEND: Optional[str] = None

    # Anthropic API (Claude Vision for metadata extraction)
    ANTHROPIC_API_KEY: str = ""

    # YouTube / Google OAuth
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/youtube/callback"
    YOUTUBE_DEFAULT_PRIVACY: str = "unlisted"  # unlisted, private, or public

    # Auth (optional, for dev mode leave empty)
    AUTH_USERNAME: str = ""
    AUTH_PASSWORD: str = ""

    # Temp directory and cleanup
    TEMP_DIR: str = "/tmp/vod-slicer"
    CLEANUP_AFTER_HOURS: int = 24

    # App
    DEBUG: bool = False
    API_PREFIX: str = "/api"

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"  # Ignore extra env vars (e.g. POSTGRES_DB from docker-compose)

    @property
    def is_desktop(self) -> bool:
        """Check if running in desktop (Tauri) mode."""
        return self.DESKTOP_MODE

    @property
    def is_sqlite(self) -> bool:
        """Check if using SQLite database."""
        return "sqlite" in self.DATABASE_URL

    def set_api_key(self, key: str) -> None:
        """Update the in-memory Anthropic API key.

        Used when the key is saved via the Settings UI so that
        workers pick up the new value without a restart.
        """
        object.__setattr__(self, "ANTHROPIC_API_KEY", key)


settings = Settings()
