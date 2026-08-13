"""Task CRUD, tags, and projects — htmx partial responses."""
from __future__ import annotations

import calendar
import mimetypes
import os
from collections import defaultdict
from datetime import date, datetime, timedelta
from datetime import time as datetime_time
from uuid import uuid4

from flask import (
    Blueprint,
    abort,
    current_app,
    make_response,
    render_template,
    request,
    send_file,
    url_for,
)
from werkzeug.utils import secure_filename

from ..extensions import db
from ..localtime import to_local, to_utc_naive
from ..models import Attachment, Comment, Project, Tag, Task, TimeEntry, get_setting, set_setting, utcnow
from ..quickparse import parse_quick_add

bp = Blueprint("tasks", __name__, url_prefix="/tasks")


def _parse_dt_local(val: str | None):
    """Parse a datetime-local input (local wall-clock) into naive UTC storage."""
    if not val:
        return None
    try:
        return to_utc_naive(datetime.fromisoformat(val))
    except ValueError:
        return None


def _add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y = d.year + m // 12
    m = m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _parse_weekdays(raw: str | None) -> set[int]:
    """'0,2,4' -> {0, 2, 4} (0=Mon..6=Sun), ignoring anything malformed."""
    out = set()
    for part in (raw or "").split(","):
        part = part.strip()
        if part.isdigit() and 0 <= int(part) <= 6:
            out.add(int(part))
    return out


_RECUR_UNIT_TO_RECURRENCE = {"day": "daily", "week": "weekly", "month": "monthly"}


def _parse_recurrence_form(recurrence: str, form) -> tuple[str, int, str]:
    """Given the resolved Repeat value, read interval/weekdays from the form.

    Plain daily/weekly/monthly presets are always interval=1 with no specific
    weekdays; "custom" maps its unit select to the underlying daily/weekly/
    monthly value and picks up interval + weekdays.
    """
    if recurrence != "custom":
        return recurrence, 1, ""

    recurrence = _RECUR_UNIT_TO_RECURRENCE.get(form.get("recurrence_unit") or "week", "weekly")
    interval_raw = form.get("recurrence_interval")
    interval = max(1, int(interval_raw)) if interval_raw else 1
    weekdays = ",".join(form.getlist("recurrence_weekdays[]")) if recurrence == "weekly" else ""
    return recurrence, interval, weekdays


def _next_occurrence(
    base: date, recurrence: str, interval: int = 1, weekdays: str | None = None
) -> date | None:
    """Next date for a recurring task, never in the past.

    ``interval`` repeats every N days/weeks/months. For weekly recurrence,
    ``weekdays`` (e.g. "0,2,4" for Mon/Wed/Fri) overrides the interval with
    "next matching weekday" — combining a multi-day-of-week schedule with a
    multi-week interval isn't supported, matching most todo apps' UX.
    """
    today = date.today()
    base = base or today
    interval = max(1, interval or 1)
    weekday_set = _parse_weekdays(weekdays) if recurrence == "weekly" else set()

    def step(d):
        if recurrence == "daily":
            return d + timedelta(days=interval)
        if recurrence == "weekly":
            if weekday_set:
                for offset in range(1, 8):
                    cand = d + timedelta(days=offset)
                    if cand.weekday() in weekday_set:
                        return cand
            return d + timedelta(weeks=interval)
        if recurrence == "monthly":
            return _add_months(d, interval)
        return None

    nxt = step(base)
    if nxt is None:
        return None
    while nxt <= today:  # don't schedule recurrences in the past
        nxt = step(nxt)
    return nxt


def _tasks_changed(body="", status=200):
    """Response that tells the planner (and any open list) to refresh."""
    resp = make_response(body, status)
    resp.headers["HX-Trigger"] = "tasks-changed"
    return resp


def planner_context() -> dict:
    """Tasks split into the planner sections: Today / Upcoming / Backlog / Done."""
    today = date.today()
    open_tasks = Task.query.filter_by(archived=False, done=False)

    sort_mode = get_setting("task_sort") or "date"
    sort_dir = get_setting("task_sort_dir") or "asc"
    reverse = sort_dir == "desc"

    if sort_mode == "priority":
        # Natural/"asc" order is highest priority first.
        prio = Task.priority.asc() if reverse else Task.priority.desc()
        today_order = (prio, Task.scheduled_date, Task.sort_order, Task.id.desc())
        upcoming_order = (prio, Task.scheduled_date, Task.sort_order)
    elif sort_mode == "time":
        # Natural/"asc" order is earliest time first; tasks without a specific
        # time always fall to the end, whichever direction is chosen.
        sched_time = Task.scheduled_time.desc() if reverse else Task.scheduled_time
        sched_date = Task.scheduled_date.desc() if reverse else Task.scheduled_date
        today_order = (
            Task.scheduled_time.is_(None), sched_time,
            sched_date, Task.sort_order, Task.id.desc(),
        )
        upcoming_order = (sched_date, Task.scheduled_time.is_(None), sched_time, Task.sort_order)
    else:  # "date" — natural/"asc" order is soonest date first (drag order within a date)
        sched_date = Task.scheduled_date.desc() if reverse else Task.scheduled_date
        today_order = (sched_date, Task.sort_order, Task.id.desc())
        upcoming_order = (sched_date, Task.sort_order)

    today_tasks = (
        open_tasks.filter(Task.scheduled_date.isnot(None), Task.scheduled_date <= today)
        .order_by(*today_order)
        .all()
    )
    upcoming_tasks = (
        open_tasks.filter(Task.scheduled_date > today)
        .order_by(*upcoming_order)
        .all()
    )
    # Backlog tasks never have a scheduled date/time, so "time" sorting can't
    # apply to them — priority is the one criterion that's always meaningful.
    backlog_tasks = (
        open_tasks.filter(Task.scheduled_date.is_(None))
        .order_by(Task.priority.desc(), Task.sort_order, Task.id.desc())
        .all()
    )
    done_tasks = (
        Task.query.filter_by(archived=False, done=True)
        .order_by(Task.completed_at.desc(), Task.id.desc())
        .all()
    )
    overdue_count = sum(
        1 for t in today_tasks if t.scheduled_date and t.scheduled_date < today
    )
    return {
        "today_tasks": today_tasks,
        "upcoming_tasks": upcoming_tasks,
        "backlog_tasks": backlog_tasks,
        "done_tasks": done_tasks,
        "overdue_count": overdue_count,
        "running": _running_entry(),
        "task_sort": sort_mode,
        "task_sort_dir": sort_dir,
    }


def render_planner():
    """Render just the planner sections (for htmx swaps into #planner)."""
    return render_template("partials/planner.html", **planner_context())


def render_board():
    """Render the Kanban board columns (for swaps into #board)."""
    return render_template("partials/board.html", **planner_context())


def _parse_view_date(date_str: str | None) -> date:
    if date_str:
        try:
            return date.fromisoformat(date_str)
        except ValueError:
            pass
    return date.today()


CAL_QUARTERS = (0, 15, 30, 45)


def calendar_context(date_str: str | None = None) -> dict:
    """Day-view calendar: one day's tasks bucketed into 15-minute slots, plus
    a backlog rail to drag anything onto the day."""
    today = date.today()
    view_date = _parse_view_date(date_str)

    open_tasks = Task.query.filter_by(archived=False, done=False)
    day_tasks = (
        open_tasks.filter(Task.scheduled_date == view_date)
        .order_by(Task.sort_order, Task.id.desc())
        .all()
    )

    tasks_by_slot = defaultdict(list)
    unscheduled_tasks = []
    for t in day_tasks:
        if t.scheduled_time:
            quarter = (t.scheduled_time.minute // 15) * 15
            tasks_by_slot[(t.scheduled_time.hour, quarter)].append(t)
        else:
            unscheduled_tasks.append(t)
    for bucket in tasks_by_slot.values():
        bucket.sort(key=lambda t: (t.scheduled_time, t.sort_order))

    backlog_tasks = (
        open_tasks.filter(Task.scheduled_date.is_(None))
        .order_by(Task.priority.desc(), Task.sort_order, Task.id.desc())
        .all()
    )

    now_local = to_local(utcnow())

    return {
        "view_date": view_date,
        "today": today,
        "prev_date": view_date - timedelta(days=1),
        "next_date": view_date + timedelta(days=1),
        "hours": range(24),
        "quarters": CAL_QUARTERS,
        "tasks_by_slot": tasks_by_slot,
        "unscheduled_tasks": unscheduled_tasks,
        "backlog_tasks": backlog_tasks,
        "now_hour": now_local.hour,
        "now_quarter": (now_local.minute // 15) * 15,
        "running": _running_entry(),
    }


def render_calendar(date_str: str | None = None):
    """Render the calendar day view (for swaps into #calendar)."""
    return render_template("partials/calendar_body.html", **calendar_context(date_str))


def _parse_date(val: str | None):
    if not val:
        return None
    try:
        return date.fromisoformat(val)
    except ValueError:
        return None


def _parse_time(val: str | None):
    if not val:
        return None
    try:
        return datetime_time.fromisoformat(val)
    except ValueError:
        return None


def _running_entry() -> TimeEntry | None:
    return TimeEntry.query.filter(TimeEntry.end_at.is_(None)).first()


@bp.get("/quick-add")
def quick_add_modal():
    """The Space-bar quick-add modal (available from any page)."""
    return render_template("partials/quick_add_modal.html")


@bp.get("/new")
def new_modal():
    """The detailed new-task modal, mirroring the edit form."""
    return render_template("partials/task_new.html")


@bp.get("/planner")
def planner():
    """Re-render the planner sections (event-driven refresh after add/change)."""
    return render_planner()


@bp.post("/sort")
def set_sort():
    """Set how Today/Upcoming are ordered: criterion (date/priority/time) and/or direction."""
    sort = request.form.get("sort")
    direction = request.form.get("dir")
    if sort in {"date", "priority", "time"}:
        set_setting("task_sort", sort)
    if direction in {"asc", "desc"}:
        set_setting("task_sort_dir", direction)
    db.session.commit()
    return render_planner()


def _get_or_create_tag(name: str) -> Tag:
    tag = Tag.query.filter(db.func.lower(Tag.name) == name.lower()).first()
    if tag is None:
        tag = Tag(name=name)
        db.session.add(tag)
    return tag


def _get_or_create_project(name: str) -> Project:
    proj = Project.query.filter(db.func.lower(Project.name) == name.lower()).first()
    if proj is None:
        proj = Project(name=name)
        db.session.add(proj)
        db.session.flush()  # assign an id
    return proj


def _apply_tag_names(task: Task, names: list[str]):
    """Set a task's tags from a list of names, creating tags as needed."""
    seen: set[str] = set()
    tags = []
    for name in names:
        name = name.strip()
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        tags.append(_get_or_create_tag(name))
    task.tags = tags


def _apply_tags(task: Task, raw: str):
    """Comma-separated tag names; create tags on the fly."""
    _apply_tag_names(task, (raw or "").split(","))


@bp.post("/")
def create():
    raw_title = (request.form.get("title") or "").strip()
    if not raw_title:
        return ("", 204)

    # Todoist-style quick-add parsing when the quick-add box is used. Explicit
    # form fields take precedence; parsed tokens fill the gaps and the title is
    # stripped of any tokens.
    parsed = parse_quick_add(raw_title) if request.form.get("quick") else None
    title = (parsed.title if parsed and parsed.title else raw_title)

    def field(key):
        val = request.form.get(key)
        return val if val not in (None, "") else None

    priority = field("priority")
    priority = int(priority) if priority else (parsed.priority if parsed else None) or 0

    estimate = field("estimate_minutes")
    estimate = int(estimate) if estimate else (parsed.estimate_minutes if parsed else None)

    # A natural date typed in quick-add ("today", "fri") plans *when* to work on
    # the task, so it fills scheduled_date (which drives the Today section).
    due = _parse_date(field("due_date"))
    scheduled = _parse_date(field("scheduled_date")) or (parsed.due_date if parsed else None)
    scheduled_time = _parse_time(field("scheduled_time"))

    project_id = field("project_id")
    project_name = field("project")
    if project_id:
        project_id = int(project_id)
    elif project_name:
        project_id = _get_or_create_project(project_name).id
    elif parsed and parsed.project:
        project_id = _get_or_create_project(parsed.project).id

    recurrence = field("recurrence") or (parsed.recurrence if parsed else "") or ""
    recurrence, recurrence_interval, recurrence_weekdays = _parse_recurrence_form(
        recurrence, request.form
    )
    task = Task(
        title=title,
        notes=request.form.get("notes", ""),
        definition_of_done=request.form.get("definition_of_done", ""),
        priority=priority,
        due_date=due,
        scheduled_date=scheduled,
        scheduled_time=scheduled_time,
        estimate_minutes=estimate,
        recurrence=recurrence,
        recurrence_interval=recurrence_interval,
        recurrence_weekdays=recurrence_weekdays,
        reminder_at=_parse_dt_local(field("reminder_at")),
        kind=field("kind") or "task",
        auto_start="1" in request.form.getlist("auto_start"),
        project_id=project_id,
    )

    tag_names = (request.form.get("tags") or "").split(",")
    if parsed:
        tag_names += parsed.tags
    _apply_tag_names(task, tag_names)

    db.session.add(task)
    db.session.commit()
    # Refresh the planner so it lands in the right section.
    return render_planner()


def _detail_modal(task: Task):
    return render_template(
        "partials/task_detail.html",
        task=task,
        projects=Project.query.order_by(Project.name).all(),
        running=_running_entry(),
    )


@bp.get("/<int:task_id>")
def detail(task_id: int):
    """Task details, opened as a modal."""
    task = db.session.get(Task, task_id) or abort(404)
    return _detail_modal(task)


@bp.get("/<int:task_id>/edit")
def edit_form(task_id: int):
    task = db.session.get(Task, task_id) or abort(404)
    return render_template(
        "partials/task_edit.html",
        task=task,
        projects=Project.query.order_by(Project.name).all(),
    )


@bp.post("/<int:task_id>")
def update(task_id: int):
    task = db.session.get(Task, task_id) or abort(404)
    task.title = (request.form.get("title") or task.title).strip()
    task.notes = request.form.get("notes", task.notes)
    task.definition_of_done = request.form.get("definition_of_done", task.definition_of_done)
    task.priority = int(request.form.get("priority") or 0)
    task.due_date = _parse_date(request.form.get("due_date"))
    task.scheduled_date = _parse_date(request.form.get("scheduled_date"))
    if "scheduled_time" in request.form:
        task.scheduled_time = _parse_time(request.form.get("scheduled_time"))
    task.estimate_minutes = (
        int(request.form["estimate_minutes"])
        if request.form.get("estimate_minutes")
        else None
    )
    if "project" in request.form:  # name-based field from the edit form
        name = (request.form.get("project") or "").strip()
        task.project_id = _get_or_create_project(name).id if name else None
    elif request.form.get("project_id"):
        task.project_id = int(request.form["project_id"])
    if "recurrence" in request.form:
        recurrence, interval, weekdays = _parse_recurrence_form(
            request.form.get("recurrence", ""), request.form
        )
        task.recurrence = recurrence
        task.recurrence_interval = interval
        task.recurrence_weekdays = weekdays
    if "reminder_at" in request.form:
        task.reminder_at = _parse_dt_local(request.form.get("reminder_at"))
    if "kind" in request.form:
        task.kind = request.form.get("kind") or "task"
    if "auto_start" in request.form:
        task.auto_start = "1" in request.form.getlist("auto_start")
    if "tags" in request.form:
        _apply_tags(task, request.form.get("tags"))
    db.session.commit()
    # Re-render the detail body in the modal; refresh the planner behind it.
    resp = make_response(render_template("partials/task_detail_body.html", task=task,
                                         running=_running_entry()))
    resp.headers["HX-Trigger"] = "tasks-changed"
    return resp


# ---- attachments -----------------------------------------------------------

# Types we're willing to render inline in the browser. Anything else (notably
# HTML and SVG, which can carry script) is always sent as a download.
_INLINE_TYPES = {
    "application/pdf", "text/plain",
    "image/png", "image/jpeg", "image/gif", "image/webp",
}


def _attachments_dir() -> str:
    d = os.path.join(current_app.config["DATA_DIR"], "attachments")
    os.makedirs(d, exist_ok=True)
    return d


def _render_attachments(task: Task):
    return render_template("partials/attachments.html", task=task,
                           attachments=task.attachments)


@bp.get("/<int:task_id>/attachments")
def attachments(task_id: int):
    task = db.session.get(Task, task_id) or abort(404)
    return _render_attachments(task)


@bp.post("/<int:task_id>/attachments")
def upload_attachment(task_id: int):
    task = db.session.get(Task, task_id) or abort(404)
    file = request.files.get("file")
    if not file or not file.filename:
        return _render_attachments(task)

    original = secure_filename(file.filename) or "file"
    stored = uuid4().hex  # opaque, no user input in the on-disk name
    path = os.path.join(_attachments_dir(), stored)
    file.save(path)

    ctype = file.mimetype or mimetypes.guess_type(original)[0] or "application/octet-stream"
    att = Attachment(
        task_id=task.id, filename=original, stored_name=stored,
        content_type=ctype, size=os.path.getsize(path),
    )
    db.session.add(att)
    db.session.commit()
    return _render_attachments(task)


def _get_attachment(token: str) -> Attachment:
    return Attachment.query.filter_by(token=token).first() or abort(404)


@bp.get("/attachments/<token>")
def download_attachment(token: str):
    att = _get_attachment(token)
    path = os.path.join(_attachments_dir(), att.stored_name)
    if not os.path.exists(path):
        abort(404)
    inline = request.args.get("view") == "1" and att.content_type in _INLINE_TYPES
    resp = make_response(send_file(
        path, mimetype=att.content_type, as_attachment=not inline,
        download_name=att.filename, conditional=True,
    ))
    # Never let the browser sniff a different (possibly executable) type, and
    # sandbox anything shown inline so it can't run script in our origin.
    resp.headers["X-Content-Type-Options"] = "nosniff"
    if inline:
        resp.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src 'self'"
    return resp


@bp.post("/attachments/<token>/delete")
def delete_attachment(token: str):
    att = _get_attachment(token)
    task = att.task
    path = os.path.join(_attachments_dir(), att.stored_name)
    db.session.delete(att)
    db.session.commit()
    try:
        os.remove(path)
    except OSError:
        pass
    return _render_attachments(task)


# ---- comments --------------------------------------------------------------

def _render_comments(task: Task):
    return render_template("partials/comments.html", task=task, comments=task.comments)


@bp.get("/<int:task_id>/comments")
def comments(task_id: int):
    task = db.session.get(Task, task_id) or abort(404)
    return _render_comments(task)


@bp.post("/<int:task_id>/comments")
def add_comment(task_id: int):
    task = db.session.get(Task, task_id) or abort(404)
    body = (request.form.get("body") or "").strip()
    if body:
        db.session.add(Comment(task_id=task.id, body=body))
        db.session.commit()
    return _render_comments(task)


@bp.post("/comments/<token>/delete")
def delete_comment(token: str):
    comment = Comment.query.filter_by(token=token).first() or abort(404)
    task = comment.task
    db.session.delete(comment)
    db.session.commit()
    return _render_comments(task)


def _mark_done(task: Task):
    """Complete a task; a recurring one spawns its next occurrence."""
    if task.done:
        return
    task.done = True
    task.completed_at = utcnow()
    # Finishing the work stops its clock: close any running timer on this task.
    running = _running_entry()
    if running and running.task_id == task.id:
        running.end_at = task.completed_at
    if task.recurrence:
        clone = Task(
            title=task.title,
            notes=task.notes,
            definition_of_done=task.definition_of_done,
            priority=task.priority,
            estimate_minutes=task.estimate_minutes,
            project_id=task.project_id,
            recurrence=task.recurrence,
            recurrence_interval=task.recurrence_interval,
            recurrence_weekdays=task.recurrence_weekdays,
            scheduled_date=_next_occurrence(
                task.scheduled_date, task.recurrence,
                task.recurrence_interval, task.recurrence_weekdays,
            ),
            scheduled_time=task.scheduled_time,
            kind=task.kind,
            auto_start=task.auto_start,
        )
        clone.tags = list(task.tags)
        task.recurrence = ""  # the completed instance is no longer recurring
        db.session.add(clone)


@bp.post("/<int:task_id>/toggle")
def toggle(task_id: int):
    task = db.session.get(Task, task_id) or abort(404)
    became_done = False
    if task.done:
        task.done = False
        task.completed_at = None
    else:
        _mark_done(task)
        became_done = True
    db.session.commit()
    # Refresh the planner so section counts and ordering stay correct.
    resp = make_response(render_planner())
    if became_done:
        resp.headers["HX-Trigger"] = "task-done"
    return resp


@bp.post("/<int:task_id>/archive")
def archive(task_id: int):
    """Tasks are archived, never deleted."""
    task = db.session.get(Task, task_id) or abort(404)
    task.archived = True
    db.session.commit()
    return _tasks_changed()


@bp.post("/<int:task_id>/unarchive")
def unarchive(task_id: int):
    task = db.session.get(Task, task_id) or abort(404)
    task.archived = False
    db.session.commit()
    return _tasks_changed()


@bp.post("/board/move")
def board_move():
    """Kanban drag: move tasks into a column (backlog/today/upcoming/done)."""
    to = request.form.get("to")
    ids = request.form.getlist("ids[]") or request.form.getlist("ids")
    today = date.today()
    became_done = False
    for position, raw in enumerate(ids):
        task = db.session.get(Task, int(raw))
        if not task:
            continue
        task.sort_order = position
        if to == "backlog":
            task.done = False
            task.scheduled_date = None
        elif to == "today":
            task.done = False
            task.scheduled_date = today
        elif to == "upcoming":
            task.done = False
            if not (task.scheduled_date and task.scheduled_date > today):
                task.scheduled_date = today + timedelta(days=1)
        elif to == "done":
            if not task.done:
                became_done = True
            _mark_done(task)  # spawns next occurrence for recurring tasks
    db.session.commit()
    resp = make_response(render_board())
    if became_done:
        resp.headers["HX-Trigger"] = "task-done"
    return resp


def _place_on_calendar(task: Task, view_date: date, hour: str, minute: str = "0") -> None:
    """Set a task's scheduled_date/scheduled_time from a calendar drop target.
    ``hour`` is "backlog", "" (the day's Unscheduled rail), or an hour number."""
    if hour == "backlog":
        task.scheduled_date = None
        task.scheduled_time = None
    elif hour == "":
        task.scheduled_date = view_date
        task.scheduled_time = None
    else:
        task.scheduled_date = view_date
        task.scheduled_time = datetime_time(int(hour), int(minute or 0))


@bp.post("/calendar/move")
def calendar_move():
    """Calendar day-view drag: drop tasks onto a 15-minute slot, the day's
    Unscheduled rail, or back to the Backlog. Position within a slot sets
    sort_order."""
    date_str = request.form.get("date")
    view_date = _parse_view_date(date_str)
    hour = request.form.get("hour", "")
    minute = request.form.get("minute") or "0"
    ids = request.form.getlist("ids[]") or request.form.getlist("ids")
    for position, raw in enumerate(ids):
        task = db.session.get(Task, int(raw))
        if not task:
            continue
        task.sort_order = position
        _place_on_calendar(task, view_date, hour, minute)
    db.session.commit()
    return render_calendar(date_str)


@bp.get("/<int:task_id>/duration-prompt")
def duration_prompt(task_id: int):
    """Modal asking for a duration when a task with no estimate is dropped
    onto a specific calendar time — the calendar can only show an event's
    real length once it has one."""
    task = db.session.get(Task, task_id) or abort(404)
    return render_template(
        "partials/duration_modal.html",
        task=task,
        hour=request.args.get("hour", ""),
        minute=request.args.get("minute", "0"),
        date=request.args.get("date", ""),
    )


@bp.post("/<int:task_id>/schedule-duration")
def schedule_duration(task_id: int):
    """Finish a calendar drop that needed a duration first: optionally set
    estimate_minutes (skipped if the "Skip" button was used), then place the
    task on the day/slot it was dropped on."""
    task = db.session.get(Task, task_id) or abort(404)
    if not request.form.get("skip"):
        minutes = request.form.get("custom_minutes") or request.form.get("preset_minutes")
        if minutes:
            try:
                task.estimate_minutes = max(1, int(minutes))
            except ValueError:
                pass
    date_str = request.form.get("date")
    view_date = _parse_view_date(date_str)
    _place_on_calendar(task, view_date, request.form.get("hour", ""), request.form.get("minute", "0"))
    db.session.commit()
    return render_calendar(date_str)


@bp.post("/<int:task_id>/plan-today")
def plan_today(task_id: int):
    """Move a task into the Today section (schedule it for today)."""
    task = db.session.get(Task, task_id) or abort(404)
    task.scheduled_date = date.today()
    db.session.commit()
    return render_planner()


@bp.post("/<int:task_id>/move-backlog")
def move_backlog(task_id: int):
    """Move a task back to the Backlog (clear its schedule)."""
    task = db.session.get(Task, task_id) or abort(404)
    task.scheduled_date = None
    db.session.commit()
    return render_planner()


def _quick_schedule_date(when: str) -> date | None:
    today = date.today()
    if when == "today":
        return today
    if when == "tomorrow":
        return today + timedelta(days=1)
    if when == "weekend":  # upcoming Saturday (today if it's already Saturday)
        return today + timedelta(days=(5 - today.weekday()) % 7)
    if when == "next_week":  # next Monday
        return today + timedelta(days=((7 - today.weekday()) % 7) or 7)
    return None  # "backlog" / unknown -> unscheduled


@bp.get("/<int:task_id>/schedule")
def schedule_modal(task_id: int):
    """Date-picker modal for scheduling a task on a chosen day."""
    task = db.session.get(Task, task_id) or abort(404)
    return render_template("partials/schedule_modal.html", task=task)


@bp.post("/<int:task_id>/schedule")
def schedule(task_id: int):
    """Set a task's scheduled date from a quick option or a custom date."""
    task = db.session.get(Task, task_id) or abort(404)
    when = request.form.get("when")
    if when:
        task.scheduled_date = _quick_schedule_date(when)
    elif request.form.get("date"):
        task.scheduled_date = _parse_date(request.form.get("date"))
    db.session.commit()
    return render_planner()


@bp.post("/archive-done")
def archive_done():
    """Archive every completed task at once, clearing out the Done section."""
    for task in Task.query.filter_by(archived=False, done=True).all():
        task.archived = True
    db.session.commit()
    # Refresh the planner and the today-summary (both listen for tasks-changed).
    return _tasks_changed()


@bp.post("/replan")
def replan():
    """Persist drag-and-drop within/between the Today and Backlog lists.

    Items in ``today_ids`` become scheduled for today; items in ``backlog_ids``
    are unscheduled. Position within each list sets ``sort_order``.
    """
    today = date.today()
    for position, raw in enumerate(request.form.getlist("today_ids[]")):
        task = db.session.get(Task, int(raw))
        if task:
            task.scheduled_date = today
            task.sort_order = position
    for position, raw in enumerate(request.form.getlist("backlog_ids[]")):
        task = db.session.get(Task, int(raw))
        if task:
            task.scheduled_date = None
            task.sort_order = position
    db.session.commit()
    return ("", 204)


# ----------------------------------------------------------- search / filter

@bp.get("/search")
def search():
    q = (request.args.get("q") or "").strip()
    project_id = request.args.get("project_id")
    tag_id = request.args.get("tag_id")
    status = request.args.get("status")  # active | done | all

    # No active filter -> show the normal planner (so clearing search restores it).
    if not (q or project_id or tag_id or status == "done"):
        return render_planner()

    query = Task.query.filter_by(archived=False)
    if q:
        like = f"%{q}%"
        query = query.filter(
            db.or_(
                Task.title.ilike(like),
                Task.notes.ilike(like),
                Task.definition_of_done.ilike(like),
            )
        )
    if project_id:
        query = query.filter_by(project_id=int(project_id))
    if tag_id:
        query = query.filter(Task.tags.any(Tag.id == int(tag_id)))
    if status == "active":
        query = query.filter_by(done=False)
    elif status == "done":
        query = query.filter_by(done=True)

    tasks = query.order_by(Task.done, Task.sort_order, Task.id.desc()).all()
    return render_template(
        "partials/search_results.html", tasks=tasks, running=_running_entry()
    )


@bp.post("/<int:task_id>/rename")
def rename(task_id: int):
    """Inline title rename (double-click on a task)."""
    task = db.session.get(Task, task_id) or abort(404)
    title = (request.form.get("title") or "").strip()
    if title:
        task.title = title
        db.session.commit()
    return _tasks_changed()


@bp.post("/bulk")
def bulk():
    """Apply an action to several selected tasks at once."""
    action = request.form.get("action")
    ids = request.form.getlist("ids[]") or request.form.getlist("ids")
    today = date.today()
    for raw in ids:
        task = db.session.get(Task, int(raw))
        if not task:
            continue
        if action == "done":
            _mark_done(task)
        elif action == "archive":
            task.archived = True
        elif action == "today":
            task.done = False
            task.scheduled_date = today
        elif action == "backlog":
            task.done = False
            task.scheduled_date = None
    db.session.commit()
    return render_planner()


# ------------------------------------------------------------ command palette

@bp.get("/command.json")
def command_search():
    """Task matches for the ⌘K command palette."""
    q = (request.args.get("q") or "").strip()
    query = Task.query.filter_by(archived=False)
    if q:
        like = f"%{q}%"
        query = query.filter(
            db.or_(
                Task.title.ilike(like),
                Task.notes.ilike(like),
                Task.definition_of_done.ilike(like),
            )
        )
    tasks = query.order_by(Task.done, Task.id.desc()).limit(8).all()
    from flask import jsonify

    return jsonify(
        [
            {
                "id": t.id,
                "title": t.title,
                "project": t.project.name if t.project else None,
                "done": t.done,
                "url": url_for("tasks.detail", task_id=t.id),
            }
            for t in tasks
        ]
    )


# --------------------------------------------------------------- projects

@bp.post("/projects")
def create_project():
    name = (request.form.get("name") or "").strip()
    if name and not Project.query.filter_by(name=name).first():
        db.session.add(Project(name=name, color=request.form.get("color") or "#4f46e5"))
        db.session.commit()
    projects = Project.query.order_by(Project.name).all()
    return render_template("partials/project_options.html", projects=projects)
