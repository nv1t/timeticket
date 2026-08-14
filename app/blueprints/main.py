"""Landing pages, settings, and JSON data portability."""
from __future__ import annotations

import urllib.error
import urllib.request
from datetime import date, datetime, time

from flask import (
    Blueprint,
    Response,
    flash,
    json,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from ..extensions import db
from ..models import (
    DEFAULT_SETTINGS,
    OfficeSession,
    PomodoroSession,
    Project,
    ProjectTemplate,
    Setting,
    Tag,
    Task,
    TimeEntry,
    all_settings,
    set_setting,
    utcnow,
)

bp = Blueprint("main", __name__)


def _running_entry() -> TimeEntry | None:
    return TimeEntry.query.filter(TimeEntry.end_at.is_(None)).first()


@bp.get("/")
def index():
    """Today / planner view — the default landing page."""
    from .tasks import planner_context

    projects = Project.query.filter_by(archived=False).order_by(Project.name).all()
    tags = Tag.query.order_by(Tag.name).all()
    return render_template(
        "index.html",
        projects=projects,
        tags=tags,
        **planner_context(),
    )


@bp.get("/today/summary")
def today_summary():
    """Small 'today at a glance' card for the planner sidebar."""
    start = datetime.combine(date.today(), datetime.min.time())
    end = datetime.combine(date.today(), datetime.max.time())
    entries = TimeEntry.query.filter(
        TimeEntry.start_at >= start, TimeEntry.start_at <= end
    ).all()
    tracked = sum(e.duration_seconds for e in entries)
    pomodoros = PomodoroSession.query.filter(
        PomodoroSession.kind == "work",
        PomodoroSession.completed.is_(True),
        PomodoroSession.start_at >= start,
        PomodoroSession.start_at <= end,
    ).count()
    pomodoros_started = PomodoroSession.query.filter(
        PomodoroSession.kind == "work",
        PomodoroSession.start_at >= start,
        PomodoroSession.start_at <= end,
    ).count()
    completed = Task.query.filter(
        Task.completed_at.isnot(None),
        Task.completed_at >= start,
        Task.completed_at <= end,
    ).count()
    from .office import office_seconds_on

    return render_template(
        "partials/today_summary.html",
        tracked=tracked,
        office=office_seconds_on(date.today()),
        pomodoros=pomodoros,
        pomodoros_started=pomodoros_started,
        completed=completed,
    )


@bp.get("/reminders.json")
def reminders_json():
    """Pending task reminders + scheduled auto-starts for the client-side scheduler.

    Two independent triggers feed this feed: a plain ``reminder_at`` bell
    (notification only) and a scheduled date+time with auto-start enabled
    (which also starts the tracker). A task can produce an entry for either
    or both.
    """
    from ..localtime import to_utc_naive

    base = Task.query.filter(Task.archived.is_(False), Task.done.is_(False))
    items = []

    for t in base.filter(Task.reminder_at.isnot(None)):
        # Stored naive-UTC; tag it so the browser reads it as an absolute
        # instant (JS treats an unqualified ISO string as *local* time).
        items.append(
            {
                "id": t.id,
                "title": t.title,
                "at": t.reminder_at.isoformat() + "Z",
                "kind": t.kind or "task",
                "auto_start": False,
                "estimate_minutes": t.estimate_minutes,
            }
        )

    scheduled = base.filter(
        Task.auto_start.is_(True),
        Task.scheduled_date.isnot(None),
        Task.scheduled_time.isnot(None),
    )
    for t in scheduled:
        # scheduled_date/scheduled_time are entered as plain local wall-clock
        # values (like due_date/scheduled_date); convert the combined instant
        # to UTC the same way reminder_at is, for a consistent wire format.
        at = to_utc_naive(datetime.combine(t.scheduled_date, t.scheduled_time))
        items.append(
            {
                "id": t.id,
                "title": t.title,
                "at": at.isoformat() + "Z",
                "kind": t.kind or "task",
                "auto_start": True,
                "estimate_minutes": t.estimate_minutes,
            }
        )

    items.sort(key=lambda r: r["at"])
    return jsonify(items)


@bp.get("/board")
def board():
    """Kanban board view of the planner buckets."""
    from .tasks import planner_context

    return render_template("board.html", **planner_context())


@bp.get("/shortcuts")
def shortcuts():
    """Keyboard-shortcuts help overlay."""
    return render_template("partials/shortcuts_modal.html")


@bp.get("/settings")
def settings_page():
    return render_template("settings.html", values=all_settings())


@bp.post("/settings")
def settings_save():
    for key in DEFAULT_SETTINGS:
        if key in request.form:
            set_setting(key, request.form[key])
    # checkboxes (absent in the form when unchecked)
    set_setting("pomodoro_auto_start", "1" if request.form.get("pomodoro_auto_start") else "0")
    set_setting("link_timer_pomodoro", "1" if request.form.get("link_timer_pomodoro") else "0")
    set_setting("pomodoro_sound", "1" if request.form.get("pomodoro_sound") else "0")
    set_setting("rolling_periods", "1" if request.form.get("rolling_periods") else "0")
    set_setting("density", "compact" if request.form.get("density") else "comfortable")
    db.session.commit()
    return redirect(url_for("main.settings_page"))


@bp.post("/settings/theme")
def settings_theme():
    """Quick theme toggle from the header (htmx)."""
    theme = request.form.get("theme", "dark")
    set_setting("theme", "light" if theme == "dark" else "dark")
    db.session.commit()
    resp = Response("", status=204)
    resp.headers["HX-Refresh"] = "true"
    return resp


# ---------------------------------------------------------------- export

@bp.get("/export.json")
def export_json():
    payload = {
        "version": 1,
        "exported_at": utcnow().isoformat() + "Z",
        "settings": all_settings(),
        "projects": [p.to_dict() for p in Project.query.all()],
        "tags": [t.to_dict() for t in Tag.query.all()],
        "tasks": [t.to_dict() for t in Task.query.all()],
        "time_entries": [e.to_dict() for e in TimeEntry.query.all()],
        "pomodoro_sessions": [s.to_dict() for s in PomodoroSession.query.all()],
        "office_sessions": [s.to_dict() for s in OfficeSession.query.all()],
        "templates": [t.to_dict() for t in ProjectTemplate.query.all()],
    }
    body = json.dumps(payload, indent=2)
    return Response(
        body,
        mimetype="application/json",
        headers={"Content-Disposition": "attachment; filename=timeticket-export.json"},
    )


# ---------------------------------------------------------------- import

def _parse_dt(val):
    if not val:
        return None
    return datetime.fromisoformat(val.replace("Z", "+00:00")).replace(tzinfo=None)


def _parse_date(val):
    if not val:
        return None
    return date.fromisoformat(val)


def _parse_time(val):
    if not val:
        return None
    return time.fromisoformat(val)


@bp.post("/import")
def import_json():
    file = request.files.get("file")
    if not file:
        return redirect(url_for("main.settings_page"))
    data = json.loads(file.read().decode("utf-8"))

    # Wipe-and-replace import (full restore semantics).
    OfficeSession.query.delete()
    PomodoroSession.query.delete()
    TimeEntry.query.delete()
    db.session.execute(db.text("DELETE FROM task_tags"))
    Task.query.delete()
    Tag.query.delete()
    Project.query.delete()
    ProjectTemplate.query.delete()
    Setting.query.delete()
    db.session.commit()

    for t in data.get("templates", []):
        db.session.add(
            ProjectTemplate(id=t.get("id"), name=t["name"], content=t.get("content", ""))
        )

    for k, v in (data.get("settings") or {}).items():
        set_setting(k, v)

    for p in data.get("projects", []):
        db.session.add(Project(id=p["id"], name=p["name"], color=p.get("color")))
    for t in data.get("tags", []):
        db.session.add(Tag(id=t["id"], name=t["name"], color=t.get("color")))
    db.session.flush()

    tag_by_id = {t.id: t for t in Tag.query.all()}
    for t in data.get("tasks", []):
        task = Task(
            id=t["id"],
            title=t["title"],
            notes=t.get("notes", ""),
            definition_of_done=t.get("definition_of_done", ""),
            done=t.get("done", False),
            priority=t.get("priority", 0),
            estimate_minutes=t.get("estimate_minutes"),
            due_date=_parse_date(t.get("due_date")),
            scheduled_date=_parse_date(t.get("scheduled_date")),
            scheduled_time=_parse_time(t.get("scheduled_time")),
            sort_order=t.get("sort_order", 0),
            archived=t.get("archived", False),
            recurrence=t.get("recurrence", ""),
            recurrence_interval=t.get("recurrence_interval", 1),
            recurrence_weekdays=t.get("recurrence_weekdays", ""),
            reminder_at=_parse_dt(t.get("reminder_at")),
            kind=t.get("kind", "task"),
            auto_start=t.get("auto_start", False),
            project_id=t.get("project_id"),
            created_at=_parse_dt(t.get("created_at")),
            completed_at=_parse_dt(t.get("completed_at")),
        )
        task.tags = [tag_by_id[tid] for tid in t.get("tag_ids", []) if tid in tag_by_id]
        db.session.add(task)
    db.session.flush()

    for e in data.get("time_entries", []):
        db.session.add(
            TimeEntry(
                id=e["id"],
                task_id=e["task_id"],
                start_at=_parse_dt(e.get("start_at")),
                end_at=_parse_dt(e.get("end_at")),
                note=e.get("note", ""),
                source=e.get("source", "timer"),
            )
        )
    for s in data.get("pomodoro_sessions", []):
        db.session.add(
            PomodoroSession(
                id=s["id"],
                task_id=s.get("task_id"),
                kind=s.get("kind", "work"),
                start_at=_parse_dt(s.get("start_at")),
                end_at=_parse_dt(s.get("end_at")),
                planned_seconds=s.get("planned_seconds", 1500),
                completed=s.get("completed", False),
            )
        )
    for s in data.get("office_sessions", []):
        db.session.add(
            OfficeSession(
                id=s["id"],
                start_at=_parse_dt(s.get("start_at")),
                end_at=_parse_dt(s.get("end_at")),
                note=s.get("note", ""),
            )
        )
    db.session.commit()
    return redirect(url_for("main.index"))


_ICS_MAX_BYTES = 10 * 1024 * 1024  # 10 MB


@bp.post("/import-ics")
def import_ics():
    """Import events from a calendar .ics feed (e.g. O365/Outlook's "Publish
    a calendar" URL, or a plain exported .ics file). Each event becomes a
    kind=meeting task; re-importing the same feed updates the matching tasks
    (by their external_uid) instead of duplicating them."""
    from .. import ics_import

    url = (request.form.get("url") or "").strip()
    file = request.files.get("file")

    if file and file.filename:
        raw = file.read(_ICS_MAX_BYTES)
    elif url:
        if not url.lower().startswith(("http://", "https://")):
            flash("Calendar URL must start with http:// or https://.", "error")
            return redirect(url_for("main.settings_page"))
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TimeTicket/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 (user-supplied URL, scheme-checked above)
                raw = resp.read(_ICS_MAX_BYTES)
        except (urllib.error.URLError, ValueError, OSError) as exc:
            flash(f"Couldn't fetch that calendar URL: {exc}", "error")
            return redirect(url_for("main.settings_page"))
    else:
        flash("Choose a .ics file or paste a calendar URL first.", "error")
        return redirect(url_for("main.settings_page"))

    try:
        window_start, window_end = ics_import.default_window()
        events = ics_import.parse_ics(raw, window_start, window_end)
    except Exception as exc:
        flash(f"Couldn't read that calendar: {exc}", "error")
        return redirect(url_for("main.settings_page"))

    existing = {
        t.external_uid: t for t in Task.query.filter(Task.external_uid.isnot(None))
    }
    created = updated = 0
    for ev in events:
        task = existing.get(ev.uid)
        if task is None:
            task = Task(external_uid=ev.uid, kind="meeting")
            db.session.add(task)
            existing[ev.uid] = task
            created += 1
        else:
            updated += 1
        task.title = ev.title
        task.scheduled_date = ev.start_date
        task.scheduled_time = ev.start_time
        task.estimate_minutes = ev.estimate_minutes
    db.session.commit()

    if created or updated:
        flash(
            f"Imported {created} new and updated {updated} existing calendar event(s).",
            "success",
        )
    else:
        flash("No events found in that calendar.", "error")
    return redirect(url_for("main.settings_page"))
