"""Time tracking — server holds the authoritative running-timer state."""
from __future__ import annotations

from datetime import UTC, date, datetime

from flask import Blueprint, abort, jsonify, make_response, render_template, request

from ..extensions import db
from ..localtime import to_utc_naive
from ..models import Task, TimeEntry, get_setting, utcnow
from .office import ensure_clocked_in
from .pomodoro import ensure_work_session
from .tasks import planner_context, render_planner

bp = Blueprint("timers", __name__, url_prefix="/timers")


def _link_pomodoro() -> bool:
    return get_setting("link_timer_pomodoro") == "1"


def _with_pomodoro_refresh(body, status=200):
    """Tell htmx to refresh the Pomodoro panel, planner, today summary, and the
    office clock (which may have auto-clocked-in)."""
    resp = make_response(body, status)
    resp.headers["HX-Trigger"] = "pomodoro-refresh, tasks-changed, office-refresh"
    return resp


def _running_entry() -> TimeEntry | None:
    return TimeEntry.query.filter(TimeEntry.end_at.is_(None)).first()


def _parse_dt_local(val: str | None):
    """Parse a datetime-local input (local wall-clock) into naive UTC storage."""
    if not val:
        return None
    try:
        return to_utc_naive(datetime.fromisoformat(val))
    except ValueError:
        return None


def start_task_timer(task: Task, plan: bool = False) -> None:
    """Start (or resume) the tracker for a task — shared by the manual
    /timers/start route and the background auto-start scheduler."""
    if plan:
        task.scheduled_date = date.today()
    # Enforce a single active timer: stop any other running entry first.
    running = _running_entry()
    if running and running.task_id != task.id:
        running.end_at = utcnow()
    if not (running and running.task_id == task.id):
        db.session.add(TimeEntry(task_id=task.id, source="timer"))
    # Working a task also runs a Pomodoro work session (unless disabled).
    if _link_pomodoro():
        ensure_work_session(task.id)
    # ...and means you're at work: auto clock-in if you forgot.
    ensure_clocked_in()
    db.session.commit()


@bp.post("/start/<int:task_id>")
def start(task_id: int):
    task = db.session.get(Task, task_id) or abort(404)
    # Starting from the "what are you working on?" picker also plans the task
    # for today, so it shows up in the Today section.
    start_task_timer(task, plan=bool(request.args.get("plan")))
    if request.args.get("view") == "planner":
        body = render_planner()
    else:
        body = render_template(
            "partials/task_item.html", task=task, running=_running_entry()
        )
    return _with_pomodoro_refresh(body)


@bp.get("/picker")
def picker():
    """The 'what are you working on?' chooser — today's tasks + backlog."""
    ctx = planner_context()
    return render_template(
        "partials/start_picker.html",
        today_tasks=[t for t in ctx["today_tasks"] if not t.done],
        backlog_tasks=[t for t in ctx["backlog_tasks"] if not t.done],
        running=ctx["running"],
    )


@bp.post("/stop")
def stop():
    running = _running_entry()
    task = running.task if running else None
    if running:
        running.end_at = utcnow()
        # The Pomodoro keeps ticking — it is only ended via the panel's
        # Stop/Complete buttons, not by stopping the task timer.
        db.session.commit()
    if task:
        body = render_template(
            "partials/task_item.html", task=task, running=_running_entry()
        )
        return _with_pomodoro_refresh(body)
    return ("", 204)


@bp.get("/status")
def status():
    """Live state for the JS clock — returns server-authoritative start time."""
    running = _running_entry()
    if not running:
        return jsonify(running=False)
    start = running.start_at
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    return jsonify(
        running=True,
        task_id=running.task_id,
        task_title=running.task.title if running.task else "",
        start_at=start.isoformat(),
        elapsed_seconds=running.duration_seconds,
    )


# --------------------------------------------------------- manual entries

@bp.get("/task/<int:task_id>/entries")
def entries(task_id: int):
    task = db.session.get(Task, task_id) or abort(404)
    items = sorted(task.time_entries, key=lambda e: e.start_at, reverse=True)
    return render_template("partials/time_entries.html", task=task, entries=items)


@bp.post("/task/<int:task_id>/entries")
def add_entry(task_id: int):
    task = db.session.get(Task, task_id) or abort(404)
    start = _parse_dt_local(request.form.get("start_at"))
    end = _parse_dt_local(request.form.get("end_at"))
    if start is None:
        abort(400)
    db.session.add(
        TimeEntry(
            task_id=task.id,
            start_at=start,
            end_at=end,
            note=request.form.get("note", ""),
            source="manual",
        )
    )
    db.session.commit()
    items = sorted(task.time_entries, key=lambda e: e.start_at, reverse=True)
    return render_template("partials/time_entries.html", task=task, entries=items)


@bp.post("/entries/<int:entry_id>")
def update_entry(entry_id: int):
    entry = db.session.get(TimeEntry, entry_id) or abort(404)
    if request.form.get("start_at"):
        entry.start_at = _parse_dt_local(request.form.get("start_at"))
    entry.end_at = _parse_dt_local(request.form.get("end_at"))
    entry.note = request.form.get("note", entry.note)
    db.session.commit()
    task = entry.task
    items = sorted(task.time_entries, key=lambda e: e.start_at, reverse=True)
    return render_template("partials/time_entries.html", task=task, entries=items)


@bp.delete("/entries/<int:entry_id>")
def delete_entry(entry_id: int):
    entry = db.session.get(TimeEntry, entry_id) or abort(404)
    task = entry.task
    db.session.delete(entry)
    db.session.commit()
    items = sorted(task.time_entries, key=lambda e: e.start_at, reverse=True)
    return render_template("partials/time_entries.html", task=task, entries=items)
