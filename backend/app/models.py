import uuid
from datetime import datetime, timezone
from enum import Enum


def _utcnow() -> datetime:
    """Return current UTC time as a naive datetime (no tzinfo).

    PostgreSQL TIMESTAMP WITHOUT TIME ZONE columns reject timezone-aware
    datetimes via asyncpg. SQLite doesn't care either way. Using naive UTC
    everywhere keeps both backends happy.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)
from sqlalchemy import Boolean, Column, String, Float, Integer, DateTime, ForeignKey, Enum as SQLEnum, Text, JSON, TypeDecorator, CHAR
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import relationship

from app.database import Base


# ── Portable UUID column type ─────────────────────────────────────────
# PostgreSQL has a native UUID type; SQLite stores UUIDs as CHAR(32) hex.
class PortableUUID(TypeDecorator):
    """Platform-independent UUID type.

    Uses PostgreSQL's UUID type when available, otherwise stores as CHAR(32).
    """
    impl = CHAR
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PG_UUID())
        else:
            return dialect.type_descriptor(CHAR(32))

    def process_bind_param(self, value, dialect):
        if value is None:
            return value
        elif dialect.name == "postgresql":
            return value if isinstance(value, uuid.UUID) else uuid.UUID(value)
        else:
            if isinstance(value, uuid.UUID):
                return value.hex
            return uuid.UUID(value).hex

    def process_result_value(self, value, dialect):
        if value is None:
            return value
        if isinstance(value, uuid.UUID):
            return value
        return uuid.UUID(value)


# Use PortableUUID instead of PostgreSQL-specific UUID
UUID = PortableUUID


class JobStatus(str, Enum):
    """Job processing status."""
    UPLOADING = "uploading"
    DETECTING = "detecting"
    REVIEW = "review"
    PROCESSING = "processing"
    DONE = "done"
    ERROR = "error"


class ClipStatus(str, Enum):
    """Clip processing status."""
    PENDING = "pending"
    PROCESSING = "processing"
    DONE = "done"
    ERROR = "error"


class Job(Base):
    """VOD upload and processing job."""
    __tablename__ = "jobs"

    id = Column(UUID(), primary_key=True, default=uuid.uuid4)
    vod_filename = Column(String(255), nullable=False)
    vod_url = Column(String(512), nullable=False)  # S3 key
    outro_url = Column(String(512), nullable=True)  # S3 key for outro
    status = Column(SQLEnum(JobStatus), default=JobStatus.UPLOADING, nullable=False)
    error_message = Column(String(1024), nullable=True)  # Error details for failed jobs
    created_at = Column(DateTime, default=_utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)

    # Relationships
    clips = relationship("Clip", back_populates="job", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Job id={self.id} status={self.status}>"


class Clip(Base):
    """Video clip extracted from VOD."""
    __tablename__ = "clips"

    id = Column(UUID(), primary_key=True, default=uuid.uuid4)
    job_id = Column(UUID(), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    start_ts = Column(Float, nullable=False)  # seconds
    end_ts = Column(Float, nullable=False)  # seconds
    order_index = Column(Integer, nullable=False)
    status = Column(SQLEnum(ClipStatus), default=ClipStatus.PENDING, nullable=False, index=True)
    output_url = Column(String(512), nullable=True)  # S3 key
    thumbnail_url = Column(String(512), nullable=True)  # S3 key
    title = Column(String(100), nullable=True)  # YouTube title
    description = Column(String(5000), nullable=True)  # YouTube description
    tags = Column(String(500), nullable=True)  # Comma-separated tags

    # ── AI-detected metadata (populated by Claude Vision) ──
    hero = Column(String(50), nullable=True, index=True)          # e.g. "Ana", "Genji"
    map_name = Column(String(100), nullable=True, index=True)     # e.g. "King's Row", "Ilios"
    game_result = Column(String(20), nullable=True, index=True)   # "victory", "defeat", "draw"
    game_mode = Column(String(20), nullable=True)                  # "competitive" or null (inferred from hero_ban)
    needs_review = Column(Boolean, default=False, nullable=False)  # flagged for manual review (e.g. exceeded max duration)
    ai_title = Column(String(200), nullable=True)     # Claude-suggested YouTube title
    ai_description = Column(String(5000), nullable=True)  # Claude-suggested description
    ai_tags = Column(String(500), nullable=True)      # Claude-suggested tags

    # YouTube upload tracking
    youtube_video_id = Column(String(50), nullable=True, index=True)   # YouTube video ID after upload
    youtube_upload_status = Column(String(20), nullable=True, index=True)  # pending, uploading, done, error
    youtube_upload_error = Column(String(500), nullable=True)  # Error message if upload failed

    created_at = Column(DateTime, default=_utcnow, nullable=False, index=True)

    # Relationships
    job = relationship("Job", back_populates="clips")

    def __repr__(self):
        return f"<Clip id={self.id} job_id={self.job_id} status={self.status}>"

    @property
    def duration(self) -> float:
        """Duration in seconds."""
        return self.end_ts - self.start_ts


class FeedbackType(str, Enum):
    """Types of feedback a user can submit."""
    MISCLASSIFICATION = "misclassification"  # Frame classified as wrong state
    GAME_FRAGMENT = "game_fragment"           # Clip is a fragment of another game (should be merged)


class ClassificationFeedback(Base):
    """User feedback on AI classification errors.

    Stores corrections for misclassified frames so future detection runs
    can use them as few-shot examples in the Claude prompt.
    """
    __tablename__ = "classification_feedback"

    id = Column(UUID(), primary_key=True, default=uuid.uuid4)
    job_id = Column(UUID(), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True, index=True)
    clip_id = Column(UUID(), ForeignKey("clips.id", ondelete="SET NULL"), nullable=True, index=True)

    # What type of feedback this is
    feedback_type = Column(String(30), nullable=False, default="misclassification", index=True)

    # What timestamp in the VOD was misclassified
    timestamp = Column(Float, nullable=False)

    # What Claude said vs what it actually was (used for misclassification)
    predicted_state = Column(String(50), nullable=True)   # e.g. "gameplay"
    corrected_state = Column(String(50), nullable=True)   # e.g. "replay"

    # Claude's confidence on the original (mis)classification: high, medium, low
    predicted_confidence = Column(String(10), nullable=True)

    # For game_fragment: which clip index this is a fragment of
    merge_target_index = Column(Integer, nullable=True)

    # User notes on why it was wrong (helps build better prompts)
    notes = Column(Text, nullable=True)

    # Optional: S3 key for the frame screenshot (for few-shot examples)
    frame_s3_key = Column(String(512), nullable=True)

    created_at = Column(DateTime, default=_utcnow, nullable=False, index=True)

    # Relationships (foreign_keys specified to handle nullable FKs)
    job = relationship("Job", foreign_keys=[job_id])
    clip = relationship("Clip", foreign_keys=[clip_id])

    def __repr__(self):
        return (
            f"<ClassificationFeedback {self.predicted_state}→{self.corrected_state} "
            f"at {self.timestamp:.0f}s>"
        )


class CorrectionType(str, Enum):
    """Types of corrections users can make during review."""
    BOUNDARY_ADJUSTED = "boundary_adjusted"   # Start/end timestamp moved
    GAME_SPLIT = "game_split"                 # One detected game split into multiple
    GAME_MERGED = "game_merged"               # Multiple detected games merged
    GAME_ADDED = "game_added"                 # User added a game the detector missed
    GAME_REMOVED = "game_removed"             # User removed a false-positive game
    RESULT_CORRECTED = "result_corrected"     # Game result was wrong


class BoundaryCorrection(Base):
    """Stores user corrections to game boundary detection.

    Each row captures a single correction made during the review phase.
    Over time, these build up a statistical picture of detection biases:
    - Are game starts consistently being detected too early/late?
    - What's the actual average game duration (vs detected)?
    - Are certain patterns being missed (merged games)?

    The detection pipeline queries these to calibrate its parameters.
    """
    __tablename__ = "boundary_corrections"

    id = Column(UUID(), primary_key=True, default=uuid.uuid4)
    job_id = Column(UUID(), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True, index=True)

    correction_type = Column(SQLEnum(CorrectionType), nullable=False, index=True)

    # Original detection values (what the algorithm produced)
    original_start_ts = Column(Float, nullable=True)
    original_end_ts = Column(Float, nullable=True)
    original_game_result = Column(String(20), nullable=True)

    # Corrected values (what the user set)
    corrected_start_ts = Column(Float, nullable=True)
    corrected_end_ts = Column(Float, nullable=True)
    corrected_game_result = Column(String(20), nullable=True)

    # Computed deltas (for quick statistical queries)
    start_delta = Column(Float, nullable=True)     # corrected - original (positive = detector was too early)
    end_delta = Column(Float, nullable=True)        # corrected - original (positive = detector ended too early)
    duration_delta = Column(Float, nullable=True)   # corrected_duration - original_duration

    # Context: was this game originally flagged for review?
    was_flagged = Column(Boolean, default=False, nullable=False)

    # Extra context stored as JSON (e.g. how many games it was split into)
    correction_metadata = Column("metadata", JSON, nullable=True)

    created_at = Column(DateTime, default=_utcnow, nullable=False, index=True)

    # Relationships
    job = relationship("Job", foreign_keys=[job_id])

    def __repr__(self):
        return (
            f"<BoundaryCorrection {self.correction_type.value} "
            f"job={self.job_id} Δstart={self.start_delta} Δend={self.end_delta}>"
        )


class YouTubeUploadStatus(str, Enum):
    """YouTube upload status per clip."""
    PENDING = "pending"
    UPLOADING = "uploading"
    DONE = "done"
    ERROR = "error"


class AppSetting(Base):
    """Simple key-value store for app-wide settings (e.g. OAuth tokens)."""
    __tablename__ = "app_settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)

    def __repr__(self):
        return f"<AppSetting key={self.key}>"
