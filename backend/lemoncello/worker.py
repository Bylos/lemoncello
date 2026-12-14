"""Celery worker for the conversion pipeline.

Run with: uv run celery -A lemoncello.worker worker --loglevel=info --concurrency=2
"""

import uuid

from celery import Celery

from lemoncello.config import settings

celery_app = Celery("lemoncello", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_track_started=True,
    # A single xvfb-run at a time per worker by default: conversion is CPU-bound.
    worker_prefetch_multiplier=1,
    task_time_limit=settings.conversion_timeout_seconds + 120,
    task_soft_time_limit=settings.conversion_timeout_seconds,
    broker_connection_retry_on_startup=True,
)


@celery_app.task(name="lemoncello.convert_score")
def convert_score_task(score_id: str) -> None:
    # Imported here so the API process never loads the conversion stack.
    from lemoncello.conversion import convert_score

    convert_score(uuid.UUID(score_id))


@celery_app.task(name="lemoncello.convert_audio_track")
def convert_audio_track_task(track_id: str) -> None:
    from lemoncello.conversion import convert_audio_track

    convert_audio_track(uuid.UUID(track_id))


@celery_app.task(name="lemoncello.export_pdf")
def export_pdf_task(score_id: str) -> None:
    from lemoncello.conversion import export_pdf

    export_pdf(uuid.UUID(score_id))


def enqueue_conversion(score_id: uuid.UUID) -> None:
    """Queue the conversion of a score on the Celery broker."""
    convert_score_task.delay(str(score_id))


def enqueue_audio_conversion(track_id: uuid.UUID) -> None:
    """Queue the MIDI -> MP3 rendering of an audio track on the Celery broker."""
    convert_audio_track_task.delay(str(track_id))


def enqueue_pdf_export(score_id: uuid.UUID) -> None:
    """Queue the on-demand PDF export of a score (M8) on the Celery broker."""

    export_pdf_task.delay(str(score_id))
