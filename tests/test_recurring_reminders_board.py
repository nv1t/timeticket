"""Recurring tasks, reminders, and the Kanban board."""
from datetime import date, timedelta

from app.blueprints.tasks import _next_occurrence
from app.extensions import db
from app.models import Task
from app.quickparse import parse_quick_add

# --------------------------------------------------------------- recurrence

def test_quickparse_recurrence():
    assert parse_quick_add("Standup every day").recurrence == "daily"
    assert parse_quick_add("Review weekly").recurrence == "weekly"
    assert parse_quick_add("Rent every month").recurrence == "monthly"
    p = parse_quick_add("Gym every monday")
    assert p.recurrence == "weekly" and p.due_date is not None  # weekday still scheduled


def test_next_occurrence_never_in_past():
    today = date.today()
    assert _next_occurrence(today, "daily") == today + timedelta(days=1)
    assert _next_occurrence(today, "weekly") == today + timedelta(weeks=1)
    # an old base rolls forward past today
    assert _next_occurrence(today - timedelta(days=30), "daily") > today


def test_next_occurrence_custom_interval():
    base = date(2026, 8, 13)  # Thursday
    assert _next_occurrence(base, "daily", 3) == date(2026, 8, 16)
    assert _next_occurrence(base, "weekly", 2) == date(2026, 8, 27)
    assert _next_occurrence(base, "monthly", 2) == date(2026, 10, 13)


def test_next_occurrence_specific_weekdays():
    thursday = date(2026, 8, 13)
    # Mon/Wed/Fri -> next hit after Thursday is Friday
    assert _next_occurrence(thursday, "weekly", 1, "0,2,4") == date(2026, 8, 14)
    friday = date(2026, 8, 14)
    # from Friday, next hit wraps to Monday
    assert _next_occurrence(friday, "weekly", 1, "0,2,4") == date(2026, 8, 17)


def test_plain_weekly_preset_ignores_stray_interval_and_weekdays(client, app):
    """Daily/Weekly/Monthly presets are always interval=1, no specific days —
    only "custom" picks those up, even if the fields are present in the POST."""
    client.post(
        "/tasks/",
        data={
            "title": "Plain weekly",
            "recurrence": "weekly",
            "recurrence_interval": "3",
            "recurrence_weekdays[]": ["0", "2"],
        },
    )
    with app.app_context():
        t = Task.query.filter_by(title="Plain weekly").first()
        assert t.recurrence == "weekly"
        assert t.recurrence_interval == 1
        assert t.recurrence_weekdays == ""


def test_custom_recurrence_persists_and_spawns_next(client, app):
    today = date.today().isoformat()
    client.post(
        "/tasks/",
        data={
            "title": "Standup",
            "recurrence": "custom",
            "recurrence_unit": "week",
            "recurrence_interval": "1",
            "recurrence_weekdays[]": ["0", "2", "4"],
            "scheduled_date": today,
        },
    )
    with app.app_context():
        t = Task.query.filter_by(title="Standup").first()
        assert t.recurrence == "weekly"
        assert t.recurrence_interval == 1
        assert t.recurrence_weekdays == "0,2,4"
        tid = t.id

    client.post(f"/tasks/{tid}/toggle")
    with app.app_context():
        clone = Task.query.filter_by(title="Standup", done=False).first()
        assert clone is not None
        assert clone.recurrence == "weekly"
        assert clone.recurrence_interval == 1
        assert clone.recurrence_weekdays == "0,2,4"
        assert clone.scheduled_date.weekday() in {0, 2, 4}


def test_completing_recurring_task_spawns_next(client, app):
    client.post("/tasks/", data={"quick": "1", "title": "Water plants every day today"})
    with app.app_context():
        t = Task.query.filter_by(title="Water plants").first()
        assert t.recurrence == "daily"
        tid = t.id

    client.post(f"/tasks/{tid}/toggle")  # complete it
    with app.app_context():
        done = db.session.get(Task, tid)
        assert done.done is True and done.recurrence == ""   # instance no longer recurs
        clones = Task.query.filter_by(title="Water plants", done=False).all()
        assert len(clones) == 1
        assert clones[0].recurrence == "daily"
        assert clones[0].scheduled_date > date.today() - timedelta(days=1)


# ---------------------------------------------------------------- reminders

def test_reminders_json_lists_pending(client, app):
    client.post("/tasks/", data={"title": "Call back"})
    with app.app_context():
        tid = Task.query.first().id
    client.post(f"/tasks/{tid}", data={"title": "Call back", "reminder_at": "2026-06-18T15:30"})
    data = client.get("/reminders.json").get_json()
    assert any(r["title"] == "Call back" and r["at"].startswith("2026-06-18T15:30") for r in data)
    # done tasks drop out of the reminder feed
    client.post(f"/tasks/{tid}/toggle")
    assert client.get("/reminders.json").get_json() == []


def test_reminders_json_auto_start_uses_scheduled_time(client, app):
    """auto_start is driven by scheduled_date + scheduled_time, not reminder_at."""
    client.post("/tasks/", data={"title": "Standup"})
    with app.app_context():
        tid = Task.query.first().id
    client.post(
        f"/tasks/{tid}",
        data={
            "title": "Standup",
            "reminder_at": "2026-06-18T08:00",  # plain bell, unrelated to auto-start
            "scheduled_date": "2026-06-18",
            "scheduled_time": "09:00",
            "kind": "meeting",
            "auto_start": "1",
        },
    )
    data = client.get("/reminders.json").get_json()
    rows = [r for r in data if r["title"] == "Standup"]
    assert len(rows) == 2  # one plain reminder entry, one auto-start entry

    reminder_row = next(r for r in rows if not r["auto_start"])
    assert reminder_row["at"].startswith("2026-06-18T08:00")

    autostart_row = next(r for r in rows if r["auto_start"])
    assert autostart_row["at"].startswith("2026-06-18T09:00")
    assert autostart_row["kind"] == "meeting"

    # unchecking auto_start (hidden fallback field submits "0") drops that entry
    client.post(
        f"/tasks/{tid}",
        data={
            "title": "Standup",
            "reminder_at": "2026-06-18T08:00",
            "scheduled_date": "2026-06-18",
            "scheduled_time": "09:00",
            "auto_start": "0",
        },
    )
    data = client.get("/reminders.json").get_json()
    rows = [r for r in data if r["title"] == "Standup"]
    assert len(rows) == 1
    assert rows[0]["auto_start"] is False


def test_create_task_with_kind_and_auto_start(client, app):
    client.post(
        "/tasks/",
        data={
            "title": "Weekly sync",
            "kind": "meeting",
            "auto_start": "1",
            "scheduled_date": "2026-06-18",
            "scheduled_time": "09:00",
        },
    )
    with app.app_context():
        t = Task.query.filter_by(title="Weekly sync").first()
        assert t.kind == "meeting"
        assert t.auto_start is True
        assert t.scheduled_time.strftime("%H:%M") == "09:00"


def test_meeting_auto_stop_defaults_on_and_can_be_turned_off(client, app):
    client.post("/tasks/", data={"title": "Standup", "kind": "meeting"})
    with app.app_context():
        t = Task.query.filter_by(title="Standup").first()
        assert t.auto_stop_meeting is True
        tid = t.id

    client.post(f"/tasks/{tid}", data={"title": "Standup", "auto_stop_meeting": "0"})
    with app.app_context():
        assert db.session.get(Task, tid).auto_stop_meeting is False

    client.post(
        f"/tasks/{tid}", data={"title": "Standup", "auto_stop_meeting": "1"}
    )
    with app.app_context():
        assert db.session.get(Task, tid).auto_stop_meeting is True


# -------------------------------------------------------------------- board

def test_board_renders(client, app):
    client.post("/tasks/", data={"title": "Boarded"})
    html = client.get("/board").data
    assert b"board-col" in html and b"Boarded" in html
    for label in (b"Today", b"Upcoming", b"Backlog", b"Done"):
        assert label in html


def test_board_move_changes_bucket(client, app):
    client.post("/tasks/", data={"title": "Mover"})
    with app.app_context():
        tid = Task.query.first().id

    client.post("/tasks/board/move", data={"to": "today", "ids[]": [str(tid)]})
    with app.app_context():
        assert db.session.get(Task, tid).scheduled_date == date.today()

    client.post("/tasks/board/move", data={"to": "done", "ids[]": [str(tid)]})
    with app.app_context():
        assert db.session.get(Task, tid).done is True

    client.post("/tasks/board/move", data={"to": "backlog", "ids[]": [str(tid)]})
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.scheduled_date is None and t.done is False
