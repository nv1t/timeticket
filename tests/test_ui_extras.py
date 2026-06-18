"""Layout/UX additions: today summary, custom report range, empty state, due colors."""
from datetime import date, datetime, timedelta

from app.blueprints.reports import _gather
from app.extensions import db
from app.models import Task, TimeEntry, utcnow


def test_empty_state_when_no_tasks(client):
    html = client.get("/").data
    assert b"No tasks yet" in html


def test_today_summary_counts(client, app):
    client.post("/tasks/", data={"title": "Done one"})
    with app.app_context():
        t = Task.query.first()
        s = datetime.combine(date.today(), datetime.min.time()).replace(hour=9)
        db.session.add(TimeEntry(task_id=t.id, start_at=s, end_at=s + timedelta(minutes=20)))
        t.done = True
        t.completed_at = utcnow()
        db.session.commit()

    html = client.get("/today/summary").data
    assert b"20m" in html      # tracked
    assert b"tracked" in html and b"done" in html


def test_reports_custom_range(app):
    with app.app_context():
        data = _gather("week", "2026-06-10", "2026-06-12")
        assert data["period"] == "custom"
        assert data["start"] == date(2026, 6, 10)
        assert data["end"] == date(2026, 6, 12)
        # swapped order is normalised
        data2 = _gather("week", "2026-06-12", "2026-06-10")
        assert data2["start"] == date(2026, 6, 10) and data2["end"] == date(2026, 6, 12)


def test_overdue_due_date_gets_class(client, app):
    client.post("/tasks/", data={"title": "Late thing"})
    with app.app_context():
        t = Task.query.first()
        t.due_date = date.today() - timedelta(days=2)
        t.scheduled_date = date.today()
        db.session.commit()
    html = client.get("/").data.decode()
    assert "meta-due overdue" in html
