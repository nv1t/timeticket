"""SQLAlchemy models for TimeTicket."""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from .extensions import db


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite stores naive datetimes)."""
    return datetime.now(UTC).replace(tzinfo=None)


# Many-to-many: tasks <-> tags
task_tags = db.Table(
    "task_tags",
    db.Column(
        "task_id", db.Integer, db.ForeignKey("task.id", ondelete="CASCADE"), primary_key=True
    ),
    db.Column(
        "tag_id", db.Integer, db.ForeignKey("tag.id", ondelete="CASCADE"), primary_key=True
    ),
)


class Category(db.Model):
    """A grouping above individual projects, e.g. "Kunden"/"Intern"/
    "Vertrieb" — lets reports roll time up by category (billable vs. internal
    split) and gives every project in it a shared default color."""

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), nullable=False, unique=True)
    color = db.Column(db.String(20), default="#4f46e5")

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "color": self.color}


class Project(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False, unique=True)
    # None -> inherit the category's color; set explicitly to override it.
    color = db.Column(db.String(20))
    category_id = db.Column(db.Integer, db.ForeignKey("category.id"))
    archived = db.Column(db.Boolean, default=False, index=True)
    created_at = db.Column(db.DateTime, default=utcnow)

    category = db.relationship("Category", backref="projects")
    tasks = db.relationship("Task", back_populates="project")

    DEFAULT_COLOR = "#4f46e5"

    @property
    def effective_color(self) -> str:
        """The color actually shown for this project: its own override, else
        its category's color, else a neutral default."""
        if self.color:
            return self.color
        if self.category and self.category.color:
            return self.category.color
        return self.DEFAULT_COLOR

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "color": self.color,
            "category_id": self.category_id,
            "category": self.category.name if self.category else None,
            "archived": self.archived,
        }


class Tag(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), nullable=False, unique=True)
    color = db.Column(db.String(20), default="#64748b")

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "color": self.color}


class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(500), nullable=False)
    notes = db.Column(db.Text, default="")  # description (markdown)
    definition_of_done = db.Column(db.Text, default="")  # what "done" means
    done = db.Column(db.Boolean, default=False, index=True)
    priority = db.Column(db.Integer, default=0)  # 0 none,1 low,2 med,3 high
    estimate_minutes = db.Column(db.Integer)  # time budget
    due_date = db.Column(db.Date)
    scheduled_date = db.Column(db.Date)
    scheduled_time = db.Column(db.Time)  # optional time-of-day on the scheduled date
    sort_order = db.Column(db.Integer, default=0)
    archived = db.Column(db.Boolean, default=False, index=True)
    recurrence = db.Column(db.String(20), default="")  # "" | daily | weekly | monthly
    recurrence_interval = db.Column(db.Integer, default=1)  # every N days/weeks/months
    # Weekly only: comma-separated weekday indices (0=Mon..6=Sun) to repeat on,
    # e.g. "0,2,4" for Mon/Wed/Fri. Empty -> same weekday as scheduled_date.
    recurrence_weekdays = db.Column(db.String(20), default="")
    reminder_at = db.Column(db.DateTime)  # optional reminder time (notification only)
    kind = db.Column(db.String(20), default="task")  # task | meeting
    # When set (with scheduled_date + scheduled_time both present), the tracker
    # auto-starts at that moment instead of waiting to be started by hand.
    auto_start = db.Column(db.Boolean, default=False)
    # Meetings only: auto-stop the tracker once estimate_minutes has elapsed,
    # rather than running until stopped by hand.
    auto_stop_meeting = db.Column(db.Boolean, default=True)
    # The scheduled instant (naive UTC) the background scheduler last fired
    # auto-start for — prevents re-firing on every poll tick and, combined
    # with an atomic claim UPDATE, de-dupes across multiple worker processes.
    last_auto_start_at = db.Column(db.DateTime)

    project_id = db.Column(db.Integer, db.ForeignKey("project.id"))

    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    completed_at = db.Column(db.DateTime)

    project = db.relationship("Project", back_populates="tasks")
    tags = db.relationship("Tag", secondary=task_tags, backref="tasks")
    time_entries = db.relationship(
        "TimeEntry", back_populates="task", cascade="all, delete-orphan"
    )
    attachments = db.relationship(
        "Attachment", back_populates="task", cascade="all, delete-orphan",
        order_by="Attachment.created_at",
    )
    comments = db.relationship(
        "Comment", back_populates="task", cascade="all, delete-orphan",
        order_by="Comment.created_at.desc()",  # newest first
    )

    @property
    def tracked_seconds(self) -> int:
        total = 0
        for e in self.time_entries:
            total += e.duration_seconds
        return total

    @property
    def tracked_minutes(self) -> int:
        return self.tracked_seconds // 60

    @property
    def has_running_timer(self) -> bool:
        return any(e.end_at is None for e in self.time_entries)

    _WEEKDAY_ABBR = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

    @property
    def recurrence_label(self) -> str:
        """Human-readable recurrence, e.g. 'every 2 weeks on Mon, Wed'."""
        if not self.recurrence:
            return ""
        n = self.recurrence_interval or 1
        unit = {"daily": "day", "weekly": "week", "monthly": "month"}.get(self.recurrence, self.recurrence)
        label = f"every {unit}" if n == 1 else f"every {n} {unit}s"
        if self.recurrence == "weekly" and self.recurrence_weekdays:
            days = [
                self._WEEKDAY_ABBR[int(i)]
                for i in self.recurrence_weekdays.split(",") if i.strip().isdigit()
            ]
            if days:
                label += " on " + ", ".join(days)
        return label

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "notes": self.notes,
            "definition_of_done": self.definition_of_done,
            "done": self.done,
            "priority": self.priority,
            "estimate_minutes": self.estimate_minutes,
            "due_date": self.due_date.isoformat() if self.due_date else None,
            "scheduled_date": self.scheduled_date.isoformat() if self.scheduled_date else None,
            "scheduled_time": self.scheduled_time.isoformat() if self.scheduled_time else None,
            "sort_order": self.sort_order,
            "archived": self.archived,
            "recurrence": self.recurrence,
            "recurrence_interval": self.recurrence_interval,
            "recurrence_weekdays": self.recurrence_weekdays,
            "reminder_at": self.reminder_at.isoformat() if self.reminder_at else None,
            "kind": self.kind,
            "auto_start": self.auto_start,
            "auto_stop_meeting": self.auto_stop_meeting,
            "project_id": self.project_id,
            "tag_ids": [t.id for t in self.tags],
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }


class TimeEntry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("task.id", ondelete="CASCADE"), index=True)
    start_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    end_at = db.Column(db.DateTime)  # NULL == currently running
    note = db.Column(db.String(500), default="")
    source = db.Column(db.String(20), default="timer")  # timer | manual | pomodoro

    task = db.relationship("Task", back_populates="time_entries")

    @property
    def running(self) -> bool:
        return self.end_at is None

    @property
    def duration_seconds(self) -> int:
        end = self.end_at or utcnow()
        start = self.start_at
        # Stored as naive UTC; normalise for subtraction.
        if start.tzinfo is None:
            start = start.replace(tzinfo=UTC)
        if end.tzinfo is None:
            end = end.replace(tzinfo=UTC)
        return max(0, int((end - start).total_seconds()))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "start_at": self.start_at.isoformat() if self.start_at else None,
            "end_at": self.end_at.isoformat() if self.end_at else None,
            "note": self.note,
            "source": self.source,
        }


class OfficeSession(db.Model):
    """A clock-in/clock-out span — true presence ("office") time.

    Deliberately independent of :class:`TimeEntry` (per-task tracking) and
    :class:`PomodoroSession` (focus): it answers "how long was I working?"
    regardless of which task, so it never feeds per-task or per-project totals.
    A row with ``end_at IS NULL`` means currently clocked in.
    """

    id = db.Column(db.Integer, primary_key=True)
    start_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    end_at = db.Column(db.DateTime)  # NULL == clocked in
    note = db.Column(db.String(500), default="")

    @property
    def running(self) -> bool:
        return self.end_at is None

    @property
    def duration_seconds(self) -> int:
        end = self.end_at or utcnow()
        start = self.start_at
        if start.tzinfo is None:
            start = start.replace(tzinfo=UTC)
        if end.tzinfo is None:
            end = end.replace(tzinfo=UTC)
        return max(0, int((end - start).total_seconds()))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "start_at": self.start_at.isoformat() if self.start_at else None,
            "end_at": self.end_at.isoformat() if self.end_at else None,
            "note": self.note,
        }


class DayOff(db.Model):
    """A whole day away from work — holiday, sick, or child sick.

    Days off are excluded from the work quota: the daily target isn't expected
    on them, so they neither count against nor toward the balance."""

    KINDS = {
        "holiday": "Holiday",
        "sick": "Sick",
        "child_sick": "Child sick",
    }

    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.Date, nullable=False, unique=True, index=True)
    kind = db.Column(db.String(20), nullable=False, default="holiday")
    note = db.Column(db.String(200), default="")

    @property
    def label(self) -> str:
        return self.KINDS.get(self.kind, self.kind)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "day": self.day.isoformat() if self.day else None,
            "kind": self.kind,
            "note": self.note,
        }


class Attachment(db.Model):
    """A file attached to a task. The bytes live on disk under DATA_DIR;
    only metadata is stored here."""

    id = db.Column(db.Integer, primary_key=True)
    # Unguessable public id used in URLs so attachments can't be enumerated.
    token = db.Column(
        db.String(32), nullable=False, unique=True, index=True, default=lambda: uuid4().hex
    )
    task_id = db.Column(
        db.Integer, db.ForeignKey("task.id", ondelete="CASCADE"), index=True
    )
    filename = db.Column(db.String(255), nullable=False)   # original name, for display
    stored_name = db.Column(db.String(64), nullable=False)  # opaque name on disk
    content_type = db.Column(db.String(120), default="application/octet-stream")
    size = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=utcnow)

    task = db.relationship("Task", back_populates="attachments")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "filename": self.filename,
            "content_type": self.content_type,
            "size": self.size,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Comment(db.Model):
    """A timestamped note on a task, for tracking progress over time."""

    id = db.Column(db.Integer, primary_key=True)
    # Unguessable public id used in URLs (e.g. delete), not the sequential id.
    token = db.Column(
        db.String(32), nullable=False, unique=True, index=True, default=lambda: uuid4().hex
    )
    task_id = db.Column(
        db.Integer, db.ForeignKey("task.id", ondelete="CASCADE"), index=True
    )
    body = db.Column(db.Text, nullable=False)  # markdown
    created_at = db.Column(db.DateTime, default=utcnow)

    task = db.relationship("Task", back_populates="comments")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "body": self.body,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class PomodoroSession(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("task.id"))
    kind = db.Column(db.String(20), default="work")  # work | short_break | long_break
    start_at = db.Column(db.DateTime, default=utcnow)
    end_at = db.Column(db.DateTime)
    planned_seconds = db.Column(db.Integer, default=1500)
    completed = db.Column(db.Boolean, default=False)

    task = db.relationship("Task")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "kind": self.kind,
            "start_at": self.start_at.isoformat() if self.start_at else None,
            "end_at": self.end_at.isoformat() if self.end_at else None,
            "planned_seconds": self.planned_seconds,
            "completed": self.completed,
        }


class ProjectTemplate(db.Model):
    """A reusable, markdown-defined set of tasks for spinning up a project."""

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    content = db.Column(db.Text, default="")  # markdown template body
    created_at = db.Column(db.DateTime, default=utcnow)

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "content": self.content}


class Setting(db.Model):
    """Single-row key/value settings store."""

    key = db.Column(db.String(60), primary_key=True)
    value = db.Column(db.String(200))


DEFAULT_SETTINGS = {
    "pomodoro_work_minutes": "25",
    "pomodoro_short_break_minutes": "5",
    "pomodoro_long_break_minutes": "15",
    "pomodoro_long_break_interval": "4",
    "pomodoro_auto_start": "0",
    "link_timer_pomodoro": "1",
    "pomodoro_sound": "1",
    "daily_work_target_minutes": "480",
    "rolling_periods": "0",
    "theme": "dark",
    "density": "comfortable",
    "task_sort": "date",
    "task_sort_dir": "asc",
}


def get_setting(key: str) -> str | None:
    row = db.session.get(Setting, key)
    if row is not None:
        return row.value
    return DEFAULT_SETTINGS.get(key)


def set_setting(key: str, value: str) -> None:
    row = db.session.get(Setting, key)
    if row is None:
        row = Setting(key=key, value=str(value))
        db.session.add(row)
    else:
        row.value = str(value)


def all_settings() -> dict:
    merged = dict(DEFAULT_SETTINGS)
    for row in Setting.query.all():
        merged[row.key] = row.value
    return merged
