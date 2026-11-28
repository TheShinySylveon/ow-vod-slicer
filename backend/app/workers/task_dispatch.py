"""Unified task dispatch for Celery (server) and desktop runner modes.

Usage:
    from app.workers.task_dispatch import dispatch_task
    result = dispatch_task("app.workers.detect.detect_games", args=("job-uuid",), queue="detection")
    print(result.id)  # Works in both modes

In server mode, this delegates to celery_app.send_task().
In desktop mode, this delegates to the DesktopTaskRunner.
"""

from app.config import settings


class TaskResult:
    """Minimal result wrapper so callers can always do `result.id`."""

    def __init__(self, task_id: str):
        self.id = task_id


def dispatch_task(task_name: str, args: tuple = (), kwargs: dict = None, queue: str = None) -> TaskResult:
    """Send a task to the appropriate backend.

    Args:
        task_name: Dotted path to the task function
        args: Positional arguments
        kwargs: Keyword arguments
        queue: Celery queue name (ignored in desktop mode)

    Returns:
        TaskResult with an `.id` attribute
    """
    if settings.is_desktop:
        from app.workers.desktop_runner import send_task
        task_id = send_task(task_name, args=args, kwargs=kwargs, queue=queue)
        return TaskResult(task_id)
    else:
        from app.workers.celery_app import celery_app
        result = celery_app.send_task(task_name, args=args, kwargs=kwargs, queue=queue)
        return TaskResult(result.id)
