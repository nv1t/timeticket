"""Scheduling a task on a chosen day via the schedule picker."""
from datetime import date, timedelta

from app.extensions import db
from app.models import Task


def _make(client, app, title="Schedule me"):
    client.post("/tasks/", data={"title": title})
    with app.app_context():
        return Task.query.filter_by(title=title).first().id


def test_schedule_modal_renders(client, app):
    tid = _make(client, app)
    r = client.get(f"/tasks/{tid}/schedule")
    assert r.status_code == 200
    assert b"modal-backdrop" in r.data
    for label in (b"Today", b"Tomorrow", b"This weekend", b"Next week"):
        assert label in r.data


def test_schedule_custom_date(client, app):
    tid = _make(client, app)
    target = (date.today() + timedelta(days=10)).isoformat()
    client.post(f"/tasks/{tid}/schedule", data={"date": target})
    with app.app_context():
        assert db.session.get(Task, tid).scheduled_date == date.fromisoformat(target)


def test_schedule_quick_options(client, app):
    tid = _make(client, app)
    client.post(f"/tasks/{tid}/schedule", data={"when": "tomorrow"})
    with app.app_context():
        assert db.session.get(Task, tid).scheduled_date == date.today() + timedelta(days=1)

    # "backlog" clears the schedule
    client.post(f"/tasks/{tid}/schedule", data={"when": "backlog"})
    with app.app_context():
        assert db.session.get(Task, tid).scheduled_date is None


def test_schedule_weekend_is_saturday(client, app):
    tid = _make(client, app)
    client.post(f"/tasks/{tid}/schedule", data={"when": "weekend"})
    with app.app_context():
        sched = db.session.get(Task, tid).scheduled_date
        assert sched.weekday() == 5  # Saturday
        assert sched >= date.today()
