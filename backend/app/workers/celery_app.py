"""Celery application configuration for Overwatch VOD slicer.

Configures task routing, retry policies, time limits, and result backend.

In desktop mode, celery is not installed. This module provides a stub
so worker files can `from app.workers.celery_app import celery_app`
without ImportError. The @celery_app.task() decorator becomes a no-op
that just returns the function unchanged.
"""

import logging

from app.config import settings

logger = logging.getLogger(__name__)

try:
    from celery import Celery
    from celery.signals import task_prerun, task_postrun

    # Initialize Celery app
    celery_app = Celery(
        "ow_vod_slicer",
        broker=settings.CELERY_BROKER_URL or settings.REDIS_URL,
        backend=settings.CELERY_RESULT_BACKEND or settings.REDIS_URL,
    )

    # Configure Celery
    celery_app.conf.update(
        # Serialization
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",

        # Timezone
        timezone="UTC",
        enable_utc=True,

        # Task execution
        task_track_started=True,
        task_time_limit=18000,  # 5 hour hard limit (default — long VODs need this)
        task_soft_time_limit=17000,  # ~4h43m soft limit

        # Result backend
        result_expires=86400,  # Results expire after 24 hours

        # Task routing
        task_routes={
            "app.workers.detect.detect_games": {"queue": "detection"},
            "app.workers.detect.redetect_region_task": {"queue": "detection"},
            "app.workers.analyze.analyze_clips": {"queue": "detection"},
            "app.workers.slice.process_all_clips": {"queue": "processing"},
            "app.workers.slice.slice_clip": {"queue": "processing"},
            "app.workers.concat.concat_clip_outro": {"queue": "processing"},
            "app.workers.thumbnail.generate_thumbnail": {"queue": "processing"},
            "app.workers.youtube_upload.upload_job_clips": {"queue": "detection"},
        },

        # Task default options
        task_default_queue="default",
        task_default_exchange="tasks",
        task_default_routing_key="task.default",

        # Retry policy
        task_acks_late=True,  # Acknowledge task after execution completes
        worker_prefetch_multiplier=1,  # Prefetch only 1 task per worker

        # Result backend compression
        result_compression="gzip",

        # Worker pool
        worker_max_tasks_per_child=1000,
        worker_disable_rate_limits=False,

        # Celery Beat schedule (periodic tasks)
        beat_schedule={
            "cleanup-temp-files": {
                "task": "app.workers.cleanup_tasks.periodic_cleanup_temp",
                "schedule": 3600.0,  # every 1 hour
            },
            "cleanup-failed-jobs": {
                "task": "app.workers.cleanup_tasks.periodic_cleanup_failed_jobs",
                "schedule": 86400.0,  # every 24 hours
            },
            "sweep-stale-jobs": {
                "task": "app.workers.cleanup_tasks.periodic_sweep_stale_jobs",
                "schedule": 1800.0,  # every 30 minutes
            },
            "cleanup-orphaned-uploads": {
                "task": "app.workers.cleanup_tasks.periodic_cleanup_orphaned_uploads",
                "schedule": 21600.0,  # every 6 hours
            },
        },

        # Task module discovery
        include=[
            "app.workers.detect",
            "app.workers.analyze",
            "app.workers.slice",
            "app.workers.concat",
            "app.workers.thumbnail",
            "app.workers.youtube_upload",
            "app.workers.cleanup_tasks",
        ],
    )

    # Register signal handlers for logging
    @task_prerun.connect
    def task_prerun_handler(sender=None, task_id=None, task=None, args=None, kwargs=None, **extra):
        logger.info(
            f"Task started: {task.name} (task_id: {task_id}, args: {args}, kwargs: {kwargs})"
        )

    @task_postrun.connect
    def task_postrun_handler(sender=None, task_id=None, task=None, args=None, kwargs=None,
                             retval=None, state=None, **extra):
        logger.info(
            f"Task completed: {task.name} (task_id: {task_id}, result: {retval})"
        )

except ImportError:
    # Desktop mode: celery is not installed.
    # Provide a stub so @celery_app.task(bind=True, ...) is a no-op decorator.
    logger.info("Celery not installed — using stub for desktop mode")

    class _CeleryStub:
        """Minimal stub that makes @celery_app.task() a passthrough decorator."""

        def task(self, *args, **kwargs):
            """Return a decorator that just returns the function unchanged."""
            def decorator(fn):
                return fn
            # Handle @celery_app.task(bind=True, ...) and @celery_app.task
            if args and callable(args[0]):
                return args[0]
            return decorator

    celery_app = _CeleryStub()
