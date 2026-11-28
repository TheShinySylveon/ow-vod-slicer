"""Desktop task runner — replaces Celery + Redis for standalone mode.

Runs detection, slicing, and other heavy tasks in background threads
using a ThreadPoolExecutor. Tasks are fire-and-forget with status
updates written directly to the database (same as the Celery workers).

Usage:
    from app.workers.desktop_runner import desktop_runner
    desktop_runner.submit("app.workers.detect.detect_games", args=("job-uuid",))
"""

import logging
import importlib
import traceback
from concurrent.futures import ThreadPoolExecutor, Future
from typing import Any, Dict, List, Optional, Tuple

from app.config import settings

logger = logging.getLogger(__name__)

# Maximum concurrent background tasks (detection is CPU/GPU heavy)
MAX_WORKERS = settings.DESKTOP_MAX_WORKERS


class _FakeRetryError(Exception):
    """Raised when a task calls self.retry() in desktop mode."""
    def __init__(self, exc, countdown):
        self.exc = exc
        self.countdown = countdown
        super().__init__(f"Task retry requested (countdown={countdown})")


class _FakeTask:
    """Minimal stand-in for Celery's bound task (`self` parameter).

    Celery tasks decorated with `bind=True` receive `self` as the first
    argument.  This fake provides the `.request` and `.retry()` interface
    so existing task code works unchanged.
    """

    def __init__(self, task_name: str, max_retries: int = 3):
        self.name = task_name
        self.max_retries = max_retries
        self.request = _FakeRequest()

    def retry(self, exc=None, countdown=60, max_retries=None):
        """Simulate Celery retry by re-raising with metadata."""
        raise _FakeRetryError(exc, countdown)


class _FakeRequest:
    """Minimal Celery request stub."""
    retries = 0


# Registry of task functions keyed by their dotted task name
_TASK_REGISTRY: Dict[str, Any] = {}


def _resolve_task(task_name: str):
    """Resolve a dotted task name to the actual function.

    e.g. "app.workers.detect.detect_games" -> the detect_games function
    """
    if task_name in _TASK_REGISTRY:
        return _TASK_REGISTRY[task_name]

    parts = task_name.rsplit(".", 1)
    if len(parts) != 2:
        raise ValueError(f"Invalid task name: {task_name}")

    module_path, func_name = parts
    try:
        module = importlib.import_module(module_path)
        func = getattr(module, func_name)
        _TASK_REGISTRY[task_name] = func
        return func
    except (ImportError, AttributeError) as e:
        raise ValueError(f"Could not resolve task {task_name}: {e}")


def _run_task(
    task_name: str,
    args: tuple,
    kwargs: dict,
    max_retries: int = 3,
):
    """Execute a task function with retry support."""
    func = _resolve_task(task_name)
    fake_self = _FakeTask(task_name, max_retries)
    attempt = 0

    while attempt <= max_retries:
        try:
            logger.info(
                f"[DesktopRunner] Starting {task_name} "
                f"(attempt {attempt + 1}/{max_retries + 1}, args={args})"
            )

            # Celery tasks decorated with bind=True expect `self` as first arg
            result = func(fake_self, *args, **kwargs)

            logger.info(f"[DesktopRunner] Completed {task_name}: {result}")
            return result

        except _FakeRetryError as retry:
            attempt += 1
            fake_self.request.retries = attempt
            logger.warning(
                f"[DesktopRunner] Task {task_name} requested retry "
                f"(attempt {attempt}/{max_retries + 1}): {retry.exc}"
            )
            if attempt > max_retries:
                logger.error(
                    f"[DesktopRunner] Task {task_name} exhausted retries"
                )
                raise retry.exc

            # In desktop mode we retry immediately (no countdown delay)
            # since there's no broker to schedule delayed retries
            import time
            wait = min(retry.countdown, 10)  # Cap wait at 10s for desktop
            logger.info(f"[DesktopRunner] Retrying in {wait}s...")
            time.sleep(wait)

        except Exception as e:
            logger.error(
                f"[DesktopRunner] Task {task_name} failed: {e}\n"
                f"{traceback.format_exc()}"
            )
            raise


class DesktopTaskRunner:
    """Thread-pool-based task runner for desktop mode."""

    def __init__(self, max_workers: int = MAX_WORKERS):
        self._pool = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="desktop-worker",
        )
        self._futures: Dict[str, Future] = {}
        logger.info(f"[DesktopRunner] Initialized with {max_workers} workers")

    def submit(
        self,
        task_name: str,
        args: tuple = (),
        kwargs: Optional[dict] = None,
        queue: Optional[str] = None,  # Ignored in desktop mode
    ) -> str:
        """Submit a task for background execution.

        Args:
            task_name: Dotted path to the task function
            args: Positional arguments for the task
            kwargs: Keyword arguments for the task
            queue: Ignored (Celery compatibility)

        Returns:
            A task ID string
        """
        import uuid
        task_id = str(uuid.uuid4())
        kwargs = kwargs or {}

        logger.info(f"[DesktopRunner] Submitting {task_name} as {task_id}")

        future = self._pool.submit(_run_task, task_name, args, kwargs)
        self._futures[task_id] = future

        # Log errors immediately when the future completes — without this,
        # exceptions are silently swallowed by ThreadPoolExecutor.
        def _on_done(f, _name=task_name, _id=task_id):
            try:
                exc = f.exception(timeout=0)
                if exc:
                    logger.error(
                        f"[DesktopRunner] Task {_name} ({_id}) FAILED: "
                        f"{type(exc).__name__}: {exc}"
                    )
                    import traceback
                    logger.error(
                        f"[DesktopRunner] Traceback:\n"
                        f"{''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))}"
                    )
            except Exception:
                pass

        future.add_done_callback(_on_done)

        # Clean up completed futures periodically
        self._cleanup_futures()

        return task_id

    def _cleanup_futures(self):
        """Remove completed futures to prevent memory leaks."""
        done_ids = [
            tid for tid, f in self._futures.items() if f.done()
        ]
        for tid in done_ids:
            del self._futures[tid]

    def get_queue_info(self) -> Dict[str, Any]:
        """Return queue depth and worker utilization info.

        Returns:
            Dict with active count, queued count, and max workers
        """
        self._cleanup_futures()
        pending = {tid: f for tid, f in self._futures.items() if not f.done()}
        running = sum(1 for f in pending.values() if f.running())
        queued = len(pending) - running

        return {
            "max_workers": self._pool._max_workers,
            "active_tasks": running,
            "queued_tasks": queued,
            "total_pending": len(pending),
        }

    def shutdown(self, wait: bool = False):
        """Shut down the thread pool."""
        logger.info("[DesktopRunner] Shutting down...")
        self._pool.shutdown(wait=wait, cancel_futures=True)


# Singleton instance
desktop_runner = DesktopTaskRunner()


def send_task(task_name: str, args: tuple = (), kwargs: dict = None, queue: str = None) -> str:
    """Celery-compatible send_task interface for desktop mode.

    This is called in place of celery_app.send_task() when DESKTOP_MODE is true.
    """
    return desktop_runner.submit(task_name, args=args, kwargs=kwargs, queue=queue)
