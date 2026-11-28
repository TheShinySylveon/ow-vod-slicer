from pydantic import BaseModel, Field
from datetime import datetime
from typing import List, Optional
from uuid import UUID

from app.models import JobStatus, ClipStatus


# Clip schemas
class ClipBase(BaseModel):
    start_ts: float = Field(..., description="Start timestamp in seconds")
    end_ts: float = Field(..., description="End timestamp in seconds")
    order_index: int = Field(..., description="Order index of clip")
    hero: Optional[str] = Field(None, max_length=50, description="Hero name")
    map_name: Optional[str] = Field(None, max_length=100, description="Map name")
    game_result: Optional[str] = Field(None, max_length=20, description="victory/defeat/draw")
    game_mode: Optional[str] = Field(None, max_length=20, description="competitive or null")


class ClipCreate(ClipBase):
    pass


class ClipUpdate(BaseModel):
    start_ts: Optional[float] = None
    end_ts: Optional[float] = None
    order_index: Optional[int] = None
    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[str] = None


class ClipResponse(ClipBase):
    id: UUID
    job_id: UUID
    status: ClipStatus
    output_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[str] = None
    hero: Optional[str] = None
    map_name: Optional[str] = None
    game_result: Optional[str] = None
    game_mode: Optional[str] = None
    needs_review: bool = False
    ai_title: Optional[str] = None
    ai_description: Optional[str] = None
    ai_tags: Optional[str] = None
    youtube_video_id: Optional[str] = None
    youtube_upload_status: Optional[str] = None
    youtube_upload_error: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


# Job schemas
class JobBase(BaseModel):
    vod_filename: str = Field(..., description="Original VOD filename")


class JobCreate(JobBase):
    pass


class JobResponse(JobBase):
    id: UUID
    vod_url: str
    outro_url: Optional[str] = None
    status: JobStatus
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    clips: List[ClipResponse] = []

    class Config:
        from_attributes = True


class JobDetailResponse(JobResponse):
    """Detailed job response with all clip information."""
    pass


class JobUpdateSplits(BaseModel):
    """Update clip split points."""
    clips: List[ClipBase] = Field(..., description="List of clips with updated timestamps")


# Upload schemas
class UploadProgress(BaseModel):
    filename: str
    size_bytes: int
    uploaded_bytes: int
    percentage: float


class UploadCompleteResponse(BaseModel):
    job_id: UUID
    vod_url: str
    message: str


class OutroUploadResponse(BaseModel):
    outro_url: str
    message: str


# Download schemas
class ClipDownloadLink(BaseModel):
    clip_id: UUID
    order_index: int
    url: str
    expires_in: int = 3600


class DownloadLinksResponse(BaseModel):
    job_id: UUID
    clips: List[ClipDownloadLink]
    expires_in: int = 3600


# Error schemas
# Zip download schemas
class JobDeleteResponse(BaseModel):
    """Response for successful job deletion."""
    job_id: UUID
    message: str


class ZipDownloadResponse(BaseModel):
    """Response for zip download generation."""
    job_id: UUID
    download_url: str
    expires_in: int = 3600
    clip_count: int


class ClipMetadataUpdate(BaseModel):
    """Update metadata for a clip (game info + YouTube metadata)."""
    hero: Optional[str] = Field(None, max_length=50, description="Hero name")
    map_name: Optional[str] = Field(None, max_length=100, description="Map name")
    game_result: Optional[str] = Field(None, max_length=20, description="victory/defeat/draw")
    title: Optional[str] = Field(None, max_length=100, description="YouTube video title")
    description: Optional[str] = Field(None, max_length=5000, description="YouTube video description")
    tags: Optional[str] = Field(None, max_length=500, description="Comma-separated tags")


class ClipMetadataItem(BaseModel):
    """Single clip metadata update with ID."""
    clip_id: UUID
    title: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=5000)
    tags: Optional[str] = Field(None, max_length=500)


class BulkMetadataUpdateRequest(BaseModel):
    """Bulk update metadata for multiple clips."""
    clips: List[ClipMetadataItem] = Field(..., max_length=100)


# ── Classification feedback schemas ──

VALID_STATES = [
    "map_vote", "hero_ban", "hero_select", "gameplay",
    "victory", "defeat", "draw",
    "potg", "stats_screen", "endorsement", "cards",
    "main_menu", "queue", "practice_range", "loading_screen",
    "waiting", "replay", "other",
]


class FeedbackCreate(BaseModel):
    """Submit a classification correction or game fragment report."""
    job_id: UUID
    clip_id: Optional[UUID] = None
    feedback_type: str = Field("misclassification", pattern=r"^(misclassification|game_fragment)$", description="Type: 'misclassification' or 'game_fragment'")
    timestamp: float = Field(..., description="VOD timestamp in seconds where the error occurred")
    predicted_state: Optional[str] = Field(None, description="What Claude classified it as")
    corrected_state: Optional[str] = Field(None, description="What it actually is")
    predicted_confidence: Optional[str] = Field(None, description="Claude's confidence on the original classification: high, medium, low")
    merge_target_index: Optional[int] = Field(None, description="For fragments: which game index this belongs to")
    notes: Optional[str] = Field(None, max_length=1000, description="Why this was wrong / distinguishing features")


class FeedbackResponse(BaseModel):
    """A stored classification correction."""
    id: UUID
    job_id: Optional[UUID] = None
    clip_id: Optional[UUID] = None
    feedback_type: str = "misclassification"
    timestamp: float
    predicted_state: Optional[str] = None
    corrected_state: Optional[str] = None
    predicted_confidence: Optional[str] = None
    merge_target_index: Optional[int] = None
    notes: Optional[str] = None
    frame_s3_key: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class FeedbackListResponse(BaseModel):
    """List of feedback items with summary stats."""
    items: List[FeedbackResponse]
    total: int
    correction_summary: dict = Field(default_factory=dict, description="Counts of predicted→corrected pairs")
