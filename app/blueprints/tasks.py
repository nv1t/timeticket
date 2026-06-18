"""Task CRUD, tags, and projects — htmx partial responses."""
from __future__ import annotations

from datetime import date, timedelta

from flask import Blueprint, abort, make_response, render_template, request

from ..extensions import db
from ..models import Project, Tag, Task, TimeEntry, utcnow
from ..quickparse import parse_quick_add

bp = Blueprint("tasks", __name__, url_prefix="/tasks")


def _tasks_changed(body="", status=200):
    """Response that tells the planner (and any open list) to refresh."""
    resp = make_response(body, status)
    resp.headers["HX-Trigger"] = "tasks-changed"
    return resp


def planner_context() -> dict:
    """Tasks split into the planner sections: Today / Upcoming / Backlog / Done."""
    today = date.today()
    open_tasks = Task.query.filter_by(archived=False, done=False)

    today_tasks = (
        open_tasks.filter(Task.scheduled_date.isnot(None), Task.scheduled_date <= today)
        .order_by(Task.scheduled_date, Task.sort_order, Task.id.desc())
        .all()
    )
    upcoming_tasks = (
        open_tasks.filter(Task.scheduled_date > today)
        .order_by(Task.scheduled_date, Task.sort_order)
        .all()
    )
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
    }


def render_planner():
    """Render just the planner sections (for htmx swaps into #planner)."""
    return render_template("partials/planner.html", **planner_context())


def _parse_date(val: str | None):
    if not val:
        return None
    try:
        return date.fromisoformat(val)
    except ValueError:
        return None


def _running_entry() -> TimeEntry | None:
    return TimeEntry.query.filter(TimeEntry.end_at.is_(None)).first()


@bp.get("/quick-add")
def quick_add_modal():
    """The Space-bar quick-add modal (available from any page)."""
    return render_template(
        "partials/quick_add_modal.html",
        projects=Project.query.order_by(Project.name).all(),
    )


@bp.get("/planner")
def planner():
    """Re-render the planner sections (event-driven refresh after add/change)."""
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

    project_id = field("project_id")
    project_name = field("project")
    if project_id:
        project_id = int(project_id)
    elif project_name:
        project_id = _get_or_create_project(project_name).id
    elif parsed and parsed.project:
        project_id = _get_or_create_project(parsed.project).id

    task = Task(
        title=title,
        notes=request.form.get("notes", ""),
        definition_of_done=request.form.get("definition_of_done", ""),
        priority=priority,
        due_date=due,
        scheduled_date=scheduled,
        estimate_minutes=estimate,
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
    if "tags" in request.form:
        _apply_tags(task, request.form.get("tags"))
    db.session.commit()
    # Re-render the detail body in the modal; refresh the planner behind it.
    resp = make_response(render_template("partials/task_detail_body.html", task=task,
                                         running=_running_entry()))
    resp.headers["HX-Trigger"] = "tasks-changed"
    return resp


@bp.post("/<int:task_id>/toggle")
def toggle(task_id: int):
    task = db.session.get(Task, task_id) or abort(404)
    task.done = not task.done
    task.completed_at = utcnow() if task.done else None
    db.session.commit()
    # Refresh the planner so section counts and ordering stay correct.
    return render_planner()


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


@bp.post("/new-day")
def new_day():
    """Start a fresh day: carry over any unfinished tasks left from previous
    days into Today, and archive everything that's done.

    Run whenever you sit down — it doesn't matter that you forgot to "close"
    yesterday, since it keys off dates rather than a nightly action.
    """
    today = date.today()

    carried = (
        Task.query.filter_by(archived=False, done=False)
        .filter(Task.scheduled_date.isnot(None), Task.scheduled_date < today)
        .all()
    )
    for task in carried:
        task.scheduled_date = today

    for task in Task.query.filter_by(archived=False, done=True).all():
        task.archived = True

    db.session.commit()
    return render_planner()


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
        query = query.filter(Task.title.ilike(f"%{q}%"))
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


# --------------------------------------------------------------- projects

@bp.post("/projects")
def create_project():
    name = (request.form.get("name") or "").strip()
    if name and not Project.query.filter_by(name=name).first():
        db.session.add(Project(name=name, color=request.form.get("color") or "#4f46e5"))
        db.session.commit()
    projects = Project.query.order_by(Project.name).all()
    return render_template("partials/project_options.html", projects=projects)
