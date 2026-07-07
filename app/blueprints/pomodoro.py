"""Pomodoro sessions — configurable durations, linked to the active task."""
from __future__ import annotations

from datetime import UTC, datetime

from flask import Blueprint, jsonify, make_response, render_template, request

from ..extensions import db
from ..localtime import to_local, to_utc_naive
from ..models import PomodoroSession, Task, TimeEntry, get_setting, utcnow
from .office import ensure_clocked_in

bp = Blueprint("pomodoro", __name__, url_prefix="/pomodoro")


def _active_session() -> PomodoroSession | None:
    return (
        PomodoroSession.query.filter(PomodoroSession.end_at.is_(None))
        .order_by(PomodoroSession.id.desc())
        .first()
    )


def _planned_seconds(kind: str) -> int:
    mapping = {
        "work": "pomodoro_work_minutes",
        "short_break": "pomodoro_short_break_minutes",
        "long_break": "pomodoro_long_break_minutes",
    }
    minutes = int(get_setting(mapping.get(kind, "pomodoro_work_minutes")) or 25)
    return minutes * 60


def _idle_minutes() -> int:
    """Work minutes to preview on the idle panel (reflects the setting)."""
    return int(get_setting("pomodoro_work_minutes") or 25)


# --- shared helpers so the timer can drive Pomodoro (does not commit) --------

def ensure_work_session(task_id: int) -> PomodoroSession:
    """Start (or keep) a work session for ``task_id``.

    Called when a task timer starts so working a task also runs a Pomodoro.
    If a work session is already running it keeps ticking — switching tasks
    just re-points its task link rather than restarting the countdown, so the
    Pomodoro tracks focus time across task switches. An active break is ended
    first before a fresh work session begins.
    """
    active = _active_session()
    if active and active.kind == "work":
        active.task_id = task_id
        return active
    if active:
        active.end_at = utcnow()
    sess = PomodoroSession(
        kind="work", task_id=task_id, planned_seconds=_planned_seconds("work")
    )
    db.session.add(sess)
    return sess


def _close_running_entry(task_id: int | None) -> None:
    """Close the running time entry for ``task_id`` (``None`` == taskless)."""
    q = TimeEntry.query.filter(TimeEntry.end_at.is_(None))
    q = q.filter(
        TimeEntry.task_id.is_(None) if task_id is None else TimeEntry.task_id == task_id
    )
    running = q.first()
    if running:
        running.end_at = utcnow()


@bp.get("/")
def panel():
    return render_template(
        "partials/pomodoro_panel.html",
        session=_active_session(),
        completed_today=_completed_today(),
        idle_minutes=_idle_minutes(),
        tasks=Task.query.filter_by(archived=False, done=False).order_by(Task.id.desc()).all(),
    )


def _completed_today() -> int:
    # "Today" is the viewer's local day; store-side timestamps are UTC.
    start = to_utc_naive(datetime.combine(to_local(utcnow()).date(), datetime.min.time()))
    return PomodoroSession.query.filter(
        PomodoroSession.kind == "work",
        PomodoroSession.completed.is_(True),
        PomodoroSession.start_at >= start,
    ).count()


@bp.post("/start")
def start():
    kind = request.form.get("kind", "work")
    task_id = request.form.get("task_id")
    task_id = int(task_id) if task_id else None

    # Close any active session first.
    active = _active_session()
    if active:
        active.end_at = utcnow()

    sess = PomodoroSession(
        kind=kind,
        task_id=task_id,
        planned_seconds=_planned_seconds(kind),
    )
    db.session.add(sess)

    # Work sessions auto-track time — even with no task, so the focus time
    # still totals into the daily tracked. Breaks track nothing.
    running = TimeEntry.query.filter(TimeEntry.end_at.is_(None)).first()
    if kind == "work":
        if running and running.task_id != task_id:
            running.end_at = utcnow()
        if not (running and running.task_id == task_id):
            db.session.add(TimeEntry(task_id=task_id, source="pomodoro"))
    elif running:
        running.end_at = utcnow()

    # A Pomodoro means you're at work: auto clock-in if you forgot.
    ensure_clocked_in()

    db.session.commit()
    return _render_after_change()


@bp.post("/complete")
def complete():
    """Marks the active session done (timer reached zero)."""
    active = _active_session()
    if active:
        active.end_at = utcnow()
        active.completed = True
        if active.kind == "work":
            _close_running_entry(active.task_id)
        db.session.commit()
    return _render_after_change()


@bp.post("/stop")
def stop():
    """User-cancelled session."""
    active = _active_session()
    if active:
        active.end_at = utcnow()
        if active.kind == "work":
            _close_running_entry(active.task_id)
        db.session.commit()
    return _render_after_change()


def _render_after_change():
    body = render_template(
        "partials/pomodoro_panel.html",
        session=_active_session(),
        completed_today=_completed_today(),
        idle_minutes=_idle_minutes(),
        tasks=Task.query.filter_by(archived=False, done=False).order_by(Task.id.desc()).all(),
    )
    # Stopping/completing a session closes the linked task's time entry, so
    # refresh the planner and today summary to drop the running-timer state.
    resp = make_response(body)
    # office-refresh: starting a session may have auto-clocked-in.
    resp.headers["HX-Trigger"] = "tasks-changed, office-refresh"
    return resp


@bp.get("/status")
def status():
    active = _active_session()
    if not active:
        return jsonify(active=False, settings=_settings_payload())
    start = active.start_at
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    elapsed = int((datetime.now(UTC) - start).total_seconds())
    return jsonify(
        active=True,
        kind=active.kind,
        task_id=active.task_id,
        planned_seconds=active.planned_seconds,
        elapsed_seconds=max(0, elapsed),
        remaining_seconds=max(0, active.planned_seconds - elapsed),
        settings=_settings_payload(),
    )


def _settings_payload() -> dict:
    return {
        "work": int(get_setting("pomodoro_work_minutes") or 25),
        "short_break": int(get_setting("pomodoro_short_break_minutes") or 5),
        "long_break": int(get_setting("pomodoro_long_break_minutes") or 15),
        "long_break_interval": int(get_setting("pomodoro_long_break_interval") or 4),
        "auto_start": get_setting("pomodoro_auto_start") == "1",
    }
