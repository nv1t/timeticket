"""Server-side auto-start for scheduled tasks/meetings.

The client also drives auto-start with a ``setTimeout`` while its tab is open,
but browsers throttle (or fully suspend) JS timers in background tabs, so a
schedule can be silently missed if nobody happens to be looking at the page.
This runs the same decision in-process on a fixed poll, independent of any
browser tab.

Safe under multiple gunicorn workers: each worker runs its own poll loop, but
an auto-start is only carried out after an atomic ``UPDATE ... WHERE`` claim
on ``task.last_auto_start_at`` — SQLite serializes writes, so at most one
worker's claim can succeed for a given task+instant; the other's affects zero
rows and it skips.
"""
from __future__ import annotations

import threading
from datetime import timedelta

POLL_SECONDS = 30
# Ignore a schedule missed by more than this (e.g. the server was down) —
# auto-start should only ever look like "it happened close to on time".
GRACE = timedelta(minutes=10)


def start(app) -> None:
    """Launch the background poll loop as a daemon thread for this process."""

    def loop() -> None:
        stop_event = threading.Event()
        while not stop_event.wait(POLL_SECONDS):
            try:
                with app.app_context():
                    _tick()
            except Exception:
                app.logger.exception("auto-start scheduler tick failed")

    threading.Thread(target=loop, daemon=True, name="auto-start-scheduler").start()


def _tick() -> None:
    from datetime import datetime

    from .blueprints.timers import start_task_timer
    from .extensions import db
    from .localtime import to_utc_naive
    from .models import Task, TimeEntry, utcnow

    now = utcnow()

    due = Task.query.filter(
        Task.archived.is_(False),
        Task.done.is_(False),
        Task.auto_start.is_(True),
        Task.scheduled_date.isnot(None),
        Task.scheduled_time.isnot(None),
    )
    for task in due:
        instant = to_utc_naive(datetime.combine(task.scheduled_date, task.scheduled_time))
        if instant > now or now - instant > GRACE:
            continue
        if task.last_auto_start_at == instant:
            continue
        if not _claim(task.id, instant):
            continue  # another worker already claimed this one
        start_task_timer(task)

    # Meetings auto-stop after their estimate — normally a client-side
    # setTimeout set at auto-start time, which needs the same tab-independent
    # backstop.
    entry = TimeEntry.query.filter(TimeEntry.end_at.is_(None)).first()
    if (
        entry
        and entry.task
        and entry.task.kind == "meeting"
        and entry.task.auto_stop_meeting
        and entry.task.estimate_minutes
    ):
        if now - entry.start_at >= timedelta(minutes=entry.task.estimate_minutes):
            entry.end_at = now
            db.session.commit()


def _claim(task_id: int, instant) -> bool:
    from .extensions import db

    result = db.session.execute(
        db.text(
            "UPDATE task SET last_auto_start_at = :instant "
            "WHERE id = :id AND (last_auto_start_at IS NULL OR last_auto_start_at != :instant)"
        ),
        {"instant": instant, "id": task_id},
    )
    db.session.commit()
    return result.rowcount == 1
