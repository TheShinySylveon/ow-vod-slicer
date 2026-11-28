"""Progress tracking for detection and processing phases.

In server mode, uses Redis for cross-process communication between
the FastAPI server and Celery workers.

In desktop mode, uses a thread-safe in-memory store since the backend
and task runner run in the same process.
"""

import json
import logging
import threading
from typing import Optional, List

from app.config import settings

logger = logging.getLogger(__name__)

# Redis key prefixes (server mode only)
PROGRESS_KEY_PREFIX = "detect_progress:"
PROCESS_PROGRESS_PREFIX = "process_progress:"
PROGRESS_TTL = 21600  # 6 hours — must exceed the task hard limit (5h) with margin

# ── In-memory store for desktop mode ─────────────────────────────────
_memory_store: dict = {}
_memory_lock = threading.Lock()

# ── Redis client (server mode only) ─────────────────────────────────
_redis_client = None


def _get_redis():
    global _redis_client
    if _redis_client is None:
        import redis
        _redis_client = redis.Redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
        )
    return _redis_client


def _mem_set(key: str, value: dict):
    with _memory_lock:
        _memory_store[key] = value


def _mem_get(key: str) -> Optional[dict]:
    with _memory_lock:
        return _memory_store.get(key)


def _mem_delete(key: str):
    with _memory_lock:
        _memory_store.pop(key, None)


# ═══════════════════════════════════════════════════════════════════════
# Detection progress
# ═══════════════════════════════════════════════════════════════════════

def update_progress(
    job_id: str,
    phase: str,
    phase_label: str,
    current: int = 0,
    total: int = 0,
    detail: str = "",
    extra: Optional[dict] = None,
):
    """Update detection progress for a job."""
    pct = 0
    if total > 0:
        pct = round((current / total) * 100, 1)

    data = {
        "phase": phase,
        "phase_label": phase_label,
        "current": current,
        "total": total,
        "percentage": pct,
        "detail": detail,
    }
    if extra:
        data["extra"] = extra

    key = f"{PROGRESS_KEY_PREFIX}{job_id}"

    if settings.is_desktop:
        _mem_set(key, data)
    else:
        try:
            r = _get_redis()
            r.set(key, json.dumps(data), ex=PROGRESS_TTL)
        except Exception as e:
            logger.debug(f"Failed to update progress: {e}")


def get_progress(job_id: str) -> Optional[dict]:
    """Get current detection progress for a job.

    If the progress data contains a preview frame key, generates a
    presigned URL so the frontend can display it.
    """
    key = f"{PROGRESS_KEY_PREFIX}{job_id}"

    if settings.is_desktop:
        data = _mem_get(key)
    else:
        data = None
        try:
            r = _get_redis()
            raw = r.get(key)
            if raw:
                data = json.loads(raw)
        except Exception as e:
            logger.debug(f"Failed to get progress: {e}")

    # Generate presigned URL for preview frame if present
    if data and data.get("extra", {}).get("latest_frame_key"):
        try:
            from app.services.storage_factory import get_storage
            storage = get_storage()
            data["extra"]["latest_frame_url"] = storage.generate_presigned_url(
                data["extra"]["latest_frame_key"], expires_in=300
            )
        except Exception as e:
            logger.debug(f"Failed to generate preview frame URL: {e}")

    return data


def clear_progress(job_id: str):
    """Clear progress data after detection completes."""
    key = f"{PROGRESS_KEY_PREFIX}{job_id}"

    if settings.is_desktop:
        _mem_delete(key)
    else:
        try:
            r = _get_redis()
            r.delete(key)
        except Exception:
            pass


# ═══════════════════════════════════════════════════════════════════════
# Processing progress (clip slicing)
# ═══════════════════════════════════════════════════════════════════════

def init_processing_progress(job_id: str, clip_ids: List[str]):
    """Initialize processing progress for a job."""
    data = {
        "total": len(clip_ids),
        "completed": 0,
        "errors": 0,
        "current_clip": None,
        "clips": [
            {"clip_id": cid, "status": "pending"}
            for cid in clip_ids
        ],
    }
    key = f"{PROCESS_PROGRESS_PREFIX}{job_id}"

    if settings.is_desktop:
        _mem_set(key, data)
    else:
        try:
            r = _get_redis()
            r.set(key, json.dumps(data), ex=PROGRESS_TTL)
        except Exception as e:
            logger.debug(f"Failed to init processing progress: {e}")


# Lua script for atomic mark_clip_processing (Redis only)
_LUA_MARK_PROCESSING = """
local key = KEYS[1]
local clip_id = ARGV[1]
local ttl = tonumber(ARGV[2])
local raw = redis.call('GET', key)
if not raw then return 0 end
local data = cjson.decode(raw)
data['current_clip'] = clip_id
for i, clip in ipairs(data['clips']) do
    if clip['clip_id'] == clip_id then
        clip['status'] = 'processing'
    end
end
redis.call('SETEX', key, ttl, cjson.encode(data))
return 1
"""


def mark_clip_processing(job_id: str, clip_id: str):
    """Mark a clip as currently being processed."""
    key = f"{PROCESS_PROGRESS_PREFIX}{job_id}"

    if settings.is_desktop:
        data = _mem_get(key)
        if not data:
            return
        data["current_clip"] = clip_id
        for clip in data["clips"]:
            if clip["clip_id"] == clip_id:
                clip["status"] = "processing"
        _mem_set(key, data)
    else:
        try:
            r = _get_redis()
            r.eval(_LUA_MARK_PROCESSING, 1, key, clip_id, str(PROGRESS_TTL))
        except Exception as e:
            logger.debug(f"Failed to mark clip processing: {e}")


# Lua script for atomic mark_clip_done — prevents race conditions (Redis only)
_LUA_MARK_DONE = """
local key = KEYS[1]
local clip_id = ARGV[1]
local ttl = tonumber(ARGV[2])
local raw = redis.call('GET', key)
if not raw then return 0 end
local data = cjson.decode(raw)
data['completed'] = (data['completed'] or 0) + 1
for i, clip in ipairs(data['clips']) do
    if clip['clip_id'] == clip_id then
        clip['status'] = 'done'
    end
end
if data['current_clip'] == clip_id then
    data['current_clip'] = cjson.null
end
redis.call('SETEX', key, ttl, cjson.encode(data))
return data['completed']
"""


def mark_clip_done(job_id: str, clip_id: str):
    """Mark a clip as done and increment completed count."""
    key = f"{PROCESS_PROGRESS_PREFIX}{job_id}"

    if settings.is_desktop:
        with _memory_lock:
            data = _memory_store.get(key)
            if not data:
                return
            data["completed"] = data.get("completed", 0) + 1
            for clip in data["clips"]:
                if clip["clip_id"] == clip_id:
                    clip["status"] = "done"
            if data.get("current_clip") == clip_id:
                data["current_clip"] = None
    else:
        try:
            r = _get_redis()
            r.eval(_LUA_MARK_DONE, 1, key, clip_id, str(PROGRESS_TTL))
        except Exception as e:
            logger.debug(f"Failed to mark clip done: {e}")


# Lua script for atomic mark_clip_error (Redis only)
_LUA_MARK_ERROR = """
local key = KEYS[1]
local clip_id = ARGV[1]
local error_msg = ARGV[2]
local ttl = tonumber(ARGV[3])
local raw = redis.call('GET', key)
if not raw then return 0 end
local data = cjson.decode(raw)
data['errors'] = (data['errors'] or 0) + 1
data['completed'] = (data['completed'] or 0) + 1
for i, clip in ipairs(data['clips']) do
    if clip['clip_id'] == clip_id then
        clip['status'] = 'error'
        clip['error'] = error_msg
    end
end
if data['current_clip'] == clip_id then
    data['current_clip'] = cjson.null
end
redis.call('SETEX', key, ttl, cjson.encode(data))
return data['errors']
"""


def mark_clip_error(job_id: str, clip_id: str, error_msg: str = ""):
    """Mark a clip as errored and increment error count."""
    key = f"{PROCESS_PROGRESS_PREFIX}{job_id}"

    if settings.is_desktop:
        with _memory_lock:
            data = _memory_store.get(key)
            if not data:
                return
            data["errors"] = data.get("errors", 0) + 1
            data["completed"] = data.get("completed", 0) + 1
            for clip in data["clips"]:
                if clip["clip_id"] == clip_id:
                    clip["status"] = "error"
                    clip["error"] = error_msg[:200]
            if data.get("current_clip") == clip_id:
                data["current_clip"] = None
    else:
        try:
            r = _get_redis()
            r.eval(_LUA_MARK_ERROR, 1, key, clip_id, error_msg[:200], str(PROGRESS_TTL))
        except Exception as e:
            logger.debug(f"Failed to mark clip error: {e}")


def get_processing_progress(job_id: str) -> Optional[dict]:
    """Get current processing progress for a job."""
    key = f"{PROCESS_PROGRESS_PREFIX}{job_id}"

    if settings.is_desktop:
        return _mem_get(key)
    else:
        try:
            r = _get_redis()
            data = r.get(key)
            if data:
                return json.loads(data)
        except Exception as e:
            logger.debug(f"Failed to get processing progress: {e}")
        return None


def clear_processing_progress(job_id: str):
    """Clear processing progress after all clips are done."""
    key = f"{PROCESS_PROGRESS_PREFIX}{job_id}"

    if settings.is_desktop:
        _mem_delete(key)
    else:
        try:
            r = _get_redis()
            r.delete(key)
        except Exception:
            pass
