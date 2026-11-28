"""Settings API — in-app configuration for API keys, creator profile,
and clip naming templates.

In desktop mode, users configure credentials through the UI instead
of environment variables.  Values are stored in the AppSetting table.
"""

import json
import logging
from typing import Optional, List, Dict

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File as FastAPIFile
from pydantic import BaseModel
from sqlalchemy import select, delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.auth import verify_auth
from app.models import AppSetting
from app.services.crypto import encrypt_value, decrypt_value

logger = logging.getLogger(__name__)
router = APIRouter()

ANTHROPIC_KEY = "anthropic_api_key"
CREATOR_PROFILE_KEY = "creator_profile"
CLIP_TEMPLATE_KEY = "clip_templates"
YOUTUBE_PRIVACY_KEY = "youtube_privacy"
GLOBAL_OUTRO_KEY = "global_outro_url"


# ── Request / Response models ────────────────────────────────────────

class ApiKeyRequest(BaseModel):
    api_key: str


class ApiKeyStatusResponse(BaseModel):
    configured: bool
    key_preview: str = ""


class CreatorProfileRequest(BaseModel):
    channel_name: str = ""
    youtube_url: str = ""
    twitch_url: str = ""
    twitter_url: str = ""
    discord_url: str = ""


class CreatorProfileResponse(BaseModel):
    channel_name: str = ""
    youtube_url: str = ""
    twitch_url: str = ""
    twitter_url: str = ""
    discord_url: str = ""


class ClipTemplatesRequest(BaseModel):
    title_template: str = "{hero} on {map} - {result}"
    description_template: str = ""
    default_tags: str = ""


class ClipTemplatesResponse(BaseModel):
    title_template: str = "{hero} on {map} - {result}"
    description_template: str = ""
    default_tags: str = ""


class YouTubePrivacyRequest(BaseModel):
    privacy: str = "unlisted"  # "unlisted", "private", or "public"


class YouTubePrivacyResponse(BaseModel):
    privacy: str = "unlisted"


class GlobalOutroResponse(BaseModel):
    configured: bool = False
    outro_url: str = ""
    filename: str = ""


class GenerateMetadataRequest(BaseModel):
    hero: Optional[str] = None
    map_name: Optional[str] = None
    game_result: Optional[str] = None
    game_number: Optional[int] = None


class GenerateMetadataResponse(BaseModel):
    title: str
    description: str
    tags: str


class BatchGenerateMetadataItem(BaseModel):
    clip_id: str
    hero: Optional[str] = None
    map_name: Optional[str] = None
    game_result: Optional[str] = None
    game_number: Optional[int] = None


class BatchGenerateMetadataRequest(BaseModel):
    clips: List[BatchGenerateMetadataItem]


class BatchGenerateMetadataResponseItem(BaseModel):
    clip_id: str
    title: str
    description: str
    tags: str


class BatchGenerateMetadataResponse(BaseModel):
    results: List[BatchGenerateMetadataResponseItem]


# ── Helpers ──────────────────────────────────────────────────────────

async def get_anthropic_key(db: AsyncSession) -> str:
    """Return the Anthropic API key from DB, falling back to env var."""
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == ANTHROPIC_KEY)
    )
    row = result.scalars().first()
    if row and row.value:
        return decrypt_value(row.value)
    from app.config import settings
    return settings.ANTHROPIC_API_KEY


async def _load_json_setting(db: AsyncSession, key: str) -> dict:
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == key)
    )
    row = result.scalars().first()
    if row and row.value:
        return json.loads(row.value)
    return {}


async def _save_json_setting(db: AsyncSession, key: str, data: dict):
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == key)
    )
    existing = result.scalars().first()
    value = json.dumps(data)
    if existing:
        existing.value = value
    else:
        db.add(AppSetting(key=key, value=value))
    await db.commit()


# ── Overwatch tag generation ─────────────────────────────────────────

# Map hero names to their roles
HERO_ROLES: Dict[str, str] = {
    # Tank
    "D.Va": "tank", "Doomfist": "tank", "Junker Queen": "tank",
    "Mauga": "tank", "Orisa": "tank", "Ramattra": "tank",
    "Reinhardt": "tank", "Roadhog": "tank", "Sigma": "tank",
    "Winston": "tank", "Wrecking Ball": "tank", "Zarya": "tank",
    "Hazard": "tank",
    # DPS
    "Ashe": "dps", "Bastion": "dps", "Cassidy": "dps",
    "Echo": "dps", "Freja": "dps", "Genji": "dps",
    "Hanzo": "dps", "Junkrat": "dps", "Mei": "dps",
    "Pharah": "dps", "Reaper": "dps", "Sojourn": "dps",
    "Soldier: 76": "dps", "Sombra": "dps", "Symmetra": "dps",
    "Torbjörn": "dps", "Tracer": "dps", "Venture": "dps",
    "Widowmaker": "dps",
    # Support
    "Ana": "support", "Baptiste": "support", "Brigitte": "support",
    "Illari": "support", "Juno": "support", "Kiriko": "support",
    "Lifeweaver": "support", "Lúcio": "support", "Mercy": "support",
    "Moira": "support", "Zenyatta": "support",
}

# Common OW map mode mappings
MAP_MODES: Dict[str, str] = {
    "King's Row": "hybrid", "Midtown": "hybrid", "Eichenwalde": "hybrid",
    "Blizzard World": "hybrid", "Hollywood": "hybrid", "Numbani": "hybrid",
    "Paraíso": "hybrid",
    "Ilios": "control", "Lijiang Tower": "control", "Nepal": "control",
    "Oasis": "control", "Busan": "control", "Antarctic Peninsula": "control",
    "Samoa": "control",
    "Circuit Royal": "escort", "Dorado": "escort", "Havana": "escort",
    "Junkertown": "escort", "Rialto": "escort", "Route 66": "escort",
    "Shambali Monastery": "escort", "Watchpoint: Gibraltar": "escort",
    "Colosseo": "push", "Esperança": "push", "New Queen Street": "push",
    "Runasapi": "push",
    "New Junk City": "flashpoint", "Suravasa": "flashpoint",
    "Throne of Anubis": "clash", "Hanaoka": "clash",
}


def generate_ow_tags(hero: Optional[str], map_name: Optional[str],
                     game_result: Optional[str]) -> List[str]:
    """Generate Overwatch-specific tags from hero, map, and result."""
    tags = ["overwatch 2", "ow2", "overwatch clips", "overwatch gameplay"]

    if hero:
        tags.append(hero.lower())
        tags.append(f"{hero.lower()} gameplay")
        tags.append(f"overwatch {hero.lower()}")
        role = HERO_ROLES.get(hero, "")
        if role:
            tags.append(role)
            tags.append(f"overwatch {role}")

    if map_name:
        tags.append(map_name.lower())
        mode = MAP_MODES.get(map_name, "")
        if mode:
            tags.append(mode)

    if game_result:
        tags.append(game_result.lower())

    tags.append("competitive")
    tags.append("ranked")

    return tags


def apply_template(template: str, hero: Optional[str], map_name: Optional[str],
                   game_result: Optional[str], game_number: Optional[int]) -> str:
    """Apply variable substitutions to a template string."""
    result = template
    result = result.replace("{hero}", hero or "Unknown Hero")
    result = result.replace("{map}", map_name or "Unknown Map")
    result = result.replace("{result}", (game_result or "").capitalize())
    result = result.replace("{number}", str(game_number) if game_number else "1")
    # Also support {Hero}, {Map}, {Result} (capitalized variants)
    result = result.replace("{Hero}", hero or "Unknown Hero")
    result = result.replace("{Map}", map_name or "Unknown Map")
    result = result.replace("{Result}", (game_result or "").capitalize())
    return result.strip()


def build_description(template: str, hero: Optional[str], map_name: Optional[str],
                      game_result: Optional[str], game_number: Optional[int],
                      profile: dict) -> str:
    """Build a full clip description from template + creator profile."""
    parts = []

    # Main description from template
    desc = apply_template(template, hero, map_name, game_result, game_number)
    if desc:
        parts.append(desc)

    # Social links footer
    links = []
    if profile.get("youtube_url"):
        links.append(f"YouTube: {profile['youtube_url']}")
    if profile.get("twitch_url"):
        links.append(f"Twitch: {profile['twitch_url']}")
    if profile.get("twitter_url"):
        links.append(f"Twitter: {profile['twitter_url']}")
    if profile.get("discord_url"):
        links.append(f"Discord: {profile['discord_url']}")

    if links or profile.get("channel_name"):
        parts.append("")  # blank line separator
        if profile.get("channel_name"):
            parts.append(f"— {profile['channel_name']}")
        parts.extend(links)

    return "\n".join(parts)


# ═══════════════════════════════════════════════════════════════════════
# ── Anthropic API Key Endpoints ───────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════

@router.get("/anthropic/status", response_model=ApiKeyStatusResponse)
async def anthropic_key_status(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> ApiKeyStatusResponse:
    """Check whether an Anthropic API key is configured."""
    key = await get_anthropic_key(db)
    if key:
        preview = "…" + key[-4:] if len(key) > 4 else "…"
        return ApiKeyStatusResponse(configured=True, key_preview=preview)
    return ApiKeyStatusResponse(configured=False)


@router.post("/anthropic/setup")
async def anthropic_key_save(
    req: ApiKeyRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Save the Anthropic API key."""
    key = req.api_key.strip()
    if not key:
        raise HTTPException(status_code=400, detail="API key is required.")

    result = await db.execute(
        select(AppSetting).where(AppSetting.key == ANTHROPIC_KEY)
    )
    existing = result.scalars().first()
    encrypted_key = encrypt_value(key)
    if existing:
        existing.value = encrypted_key
        logger.info(f"Updating existing API key row")
    else:
        db.add(AppSetting(key=ANTHROPIC_KEY, value=encrypted_key))
        logger.info(f"Inserting new API key row")
    await db.commit()
    logger.info("db.commit() completed")

    # Verify it actually persisted by re-reading
    verify = await db.execute(
        select(AppSetting).where(AppSetting.key == ANTHROPIC_KEY)
    )
    row = verify.scalars().first()
    logger.info(f"Verify after save: row={'found, len=' + str(len(row.value)) if row else 'NOT FOUND'}")

    from app.config import settings as cfg
    cfg.set_api_key(key)

    logger.info("Anthropic API key saved via settings UI")
    return {"message": "Anthropic API key saved."}


@router.post("/anthropic/setup/remove")
async def anthropic_key_remove(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Remove the stored Anthropic API key."""
    await db.execute(
        sa_delete(AppSetting).where(AppSetting.key == ANTHROPIC_KEY)
    )
    await db.commit()
    logger.info("Anthropic API key removed")
    return {"message": "Anthropic API key removed."}


# ═══════════════════════════════════════════════════════════════════════
# ── Creator Profile Endpoints ─────────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════

@router.get("/profile", response_model=CreatorProfileResponse)
async def get_creator_profile(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> CreatorProfileResponse:
    """Get the saved creator profile."""
    data = await _load_json_setting(db, CREATOR_PROFILE_KEY)
    return CreatorProfileResponse(**data)


@router.post("/profile")
async def save_creator_profile(
    req: CreatorProfileRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Save the creator profile (channel name + social links)."""
    await _save_json_setting(db, CREATOR_PROFILE_KEY, req.model_dump())
    logger.info("Creator profile saved")
    return {"message": "Creator profile saved."}


# ═══════════════════════════════════════════════════════════════════════
# ── Clip Template Endpoints ───────────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════

@router.get("/templates", response_model=ClipTemplatesResponse)
async def get_clip_templates(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> ClipTemplatesResponse:
    """Get the saved clip naming templates."""
    data = await _load_json_setting(db, CLIP_TEMPLATE_KEY)
    return ClipTemplatesResponse(**data) if data else ClipTemplatesResponse()


@router.post("/templates")
async def save_clip_templates(
    req: ClipTemplatesRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Save clip naming templates."""
    await _save_json_setting(db, CLIP_TEMPLATE_KEY, req.model_dump())
    logger.info("Clip templates saved")
    return {"message": "Clip templates saved."}


# ═══════════════════════════════════════════════════════════════════════
# ── YouTube Privacy Setting ──────────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════

@router.get("/youtube-privacy", response_model=YouTubePrivacyResponse)
async def get_youtube_privacy(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> YouTubePrivacyResponse:
    """Get the saved YouTube upload privacy setting."""
    data = await _load_json_setting(db, YOUTUBE_PRIVACY_KEY)
    return YouTubePrivacyResponse(**data) if data else YouTubePrivacyResponse()


@router.post("/youtube-privacy")
async def save_youtube_privacy(
    req: YouTubePrivacyRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Save the YouTube upload privacy setting."""
    valid = {"unlisted", "private", "public"}
    if req.privacy not in valid:
        raise HTTPException(status_code=400, detail=f"Invalid privacy. Must be one of: {', '.join(valid)}")
    await _save_json_setting(db, YOUTUBE_PRIVACY_KEY, req.model_dump())
    logger.info(f"YouTube privacy saved: {req.privacy}")
    return {"message": f"YouTube privacy set to {req.privacy}."}


# ═══════════════════════════════════════════════════════════════════════
# ── Global Outro ────────────────────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════

@router.get("/outro", response_model=GlobalOutroResponse)
async def get_global_outro(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> GlobalOutroResponse:
    """Get the saved global outro setting."""
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == GLOBAL_OUTRO_KEY)
    )
    row = result.scalars().first()
    if row and row.value:
        data = json.loads(row.value)
        return GlobalOutroResponse(
            configured=True,
            outro_url=data.get("outro_url", ""),
            filename=data.get("filename", ""),
        )
    return GlobalOutroResponse()


@router.post("/outro", response_model=GlobalOutroResponse)
async def upload_global_outro(
    file: UploadFile = FastAPIFile(...),
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> GlobalOutroResponse:
    """Upload a global default outro video."""
    from app.services.storage_factory import get_storage

    filename = file.filename or "outro.mp4"
    file_ext = filename.rsplit(".", 1)[-1] if "." in filename else "mp4"
    s3_key = f"assets/global_outro.{file_ext}"

    await file.seek(0)
    storage = get_storage()
    storage.upload_file(
        file.file,
        s3_key,
        content_type=file.content_type or "video/mp4",
    )

    # Save the S3 key and filename in AppSetting
    data = {"outro_url": s3_key, "filename": filename}
    await _save_json_setting(db, GLOBAL_OUTRO_KEY, data)

    logger.info(f"Global outro uploaded: {s3_key} ({filename})")
    return GlobalOutroResponse(configured=True, outro_url=s3_key, filename=filename)


@router.delete("/outro")
async def remove_global_outro(
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
):
    """Remove the global outro setting (does not delete the file from storage)."""
    await db.execute(
        sa_delete(AppSetting).where(AppSetting.key == GLOBAL_OUTRO_KEY)
    )
    await db.commit()
    logger.info("Global outro setting removed")
    return {"message": "Global outro removed."}


# ═══════════════════════════════════════════════════════════════════════
# ── Auto-Generate Metadata ──────────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════


def _generate_metadata_from_templates(
    hero: Optional[str], map_name: Optional[str],
    game_result: Optional[str], game_number: Optional[int],
    templates: dict, profile: dict,
) -> GenerateMetadataResponse:
    """Pure function: build title/description/tags from templates + profile."""
    title_tpl = templates.get("title_template", "{hero} on {map} - {result}")
    desc_tpl = templates.get("description_template", "")
    user_default_tags = templates.get("default_tags", "")

    title = apply_template(title_tpl, hero, map_name, game_result, game_number)

    description = build_description(
        desc_tpl, hero, map_name, game_result, game_number, profile,
    )

    auto_tags = generate_ow_tags(hero, map_name, game_result)
    if user_default_tags:
        extra = [t.strip() for t in user_default_tags.split(",") if t.strip()]
        auto_tags.extend(extra)

    seen = set()
    unique_tags = []
    for t in auto_tags:
        low = t.lower()
        if low not in seen:
            seen.add(low)
            unique_tags.append(t)

    tags_str = ", ".join(unique_tags)

    title = title[:100]
    tags_str = tags_str[:500]

    return GenerateMetadataResponse(title=title, description=description, tags=tags_str)


@router.post("/generate-metadata", response_model=GenerateMetadataResponse)
async def generate_clip_metadata(
    req: GenerateMetadataRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> GenerateMetadataResponse:
    """Generate title, description, and tags for a single clip.
    Pure template substitution — no AI involved."""
    templates = (await _load_json_setting(db, CLIP_TEMPLATE_KEY)) or {}
    profile = (await _load_json_setting(db, CREATOR_PROFILE_KEY)) or {}
    return _generate_metadata_from_templates(
        req.hero, req.map_name, req.game_result, req.game_number,
        templates, profile,
    )


@router.post("/generate-metadata/batch", response_model=BatchGenerateMetadataResponse)
async def batch_generate_clip_metadata(
    req: BatchGenerateMetadataRequest,
    db: AsyncSession = Depends(get_db),
    auth: Optional[str] = Depends(verify_auth),
) -> BatchGenerateMetadataResponse:
    """Generate title, description, and tags for multiple clips in one call.
    Loads templates/profile once and applies to all clips."""
    templates = (await _load_json_setting(db, CLIP_TEMPLATE_KEY)) or {}
    profile = (await _load_json_setting(db, CREATOR_PROFILE_KEY)) or {}

    results = []
    for item in req.clips:
        meta = _generate_metadata_from_templates(
            item.hero, item.map_name, item.game_result, item.game_number,
            templates, profile,
        )
        results.append(BatchGenerateMetadataResponseItem(
            clip_id=item.clip_id,
            title=meta.title,
            description=meta.description,
            tags=meta.tags,
        ))

    return BatchGenerateMetadataResponse(results=results)
