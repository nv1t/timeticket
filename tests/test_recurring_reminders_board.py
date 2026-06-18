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
