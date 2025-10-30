import os
from celery import Celery

# Central Celery app for the CSVProcessor package.
# Tasks and other modules should import celery from here to avoid circular imports.
def _make_celery():
    broker = os.environ.get('CELERY_BROKER_URL', 'redis://redis:6379/0')
    backend = os.environ.get('CELERY_RESULT_BACKEND', 'redis://redis:6379/0')
    celery = Celery('Source.CSVProcessor', broker=broker, backend=backend)
    celery.conf.update(
        task_track_started=True,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
    )
    return celery


celery = _make_celery()
