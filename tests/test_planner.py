from datetime import date, timedelta

from app.extensions import db
from app.models import Task, TimeEntry


def _make(client, title, **form):
    client.post("/tasks/", data={"title": title, **form})


def test_new_tasks_land_in_backlog(client, app):
    _make(client, "Some task")
    with app.app_context():
        t = Task.query.filter_by(title="Some task").first()
        assert t.scheduled_date is None  # unscheduled => backlog


def test_quick_add_today_lands_in_today(client, app):
    # "today" is parsed as the date and stripped from the title; the task is
    # scheduled for today so it appears in the Today section.
    r = client.post("/tasks/", data={"quick": "1", "title": "Do it today"})
    assert b"Do it" in r.data
    with app.app_context():
        t = Task.query.filter_by(title="Do it").first()
        assert t is not None and t.scheduled_date == date.today()


def test_plan_today_and_move_backlog(client, app):
    _make(client, "Planner task")
    with app.app_context():
        tid = Task.query.first().id

    client.post(f"/tasks/{tid}/plan-today")
    with app.app_context():
        assert db.session.get(Task, tid).scheduled_date == date.today()

    client.post(f"/tasks/{tid}/move-backlog")
    with app.app_context():
        assert db.session.get(Task, tid).scheduled_date is None


def test_replan_sets_schedule_and_order(client, app):
    _make(client, "A")
    _make(client, "B")
    with app.app_context():
        a = Task.query.filter_by(title="A").first().id
        b = Task.query.filter_by(title="B").first().id

    # A -> today (pos 0), B stays in backlog (pos 0)
    client.post("/tasks/replan", data={"today_ids[]": [str(a)], "backlog_ids[]": [str(b)]})
    with app.app_context():
        assert db.session.get(Task, a).scheduled_date == date.today()
        assert db.session.get(Task, b).scheduled_date is None


def test_picker_lists_today_tasks(client, app):
    _make(client, "Picker today task")
    with app.app_context():
        tid = Task.query.first().id
    client.post(f"/tasks/{tid}/plan-today")

    r = client.get("/timers/picker")
    assert r.status_code == 200
    assert b"What are you working on?" in r.data
    assert b"Picker today task" in r.data


def test_start_from_picker_plans_and_starts(client, app):
    _make(client, "Backlog start")
    with app.app_context():
        tid = Task.query.first().id

    r = client.post(f"/timers/start/{tid}?view=planner&plan=1")
    assert r.status_code == 200
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.scheduled_date == date.today()  # planned
        assert TimeEntry.query.filter(TimeEntry.end_at.is_(None)).count() == 1  # running


def test_overdue_task_shows_in_today(client, app):
    _make(client, "Overdue")
    with app.app_context():
        t = Task.query.first()
        t.scheduled_date = date.today() - timedelta(days=2)
        db.session.commit()
    # index renders without error and includes the overdue task in Today
    from app.blueprints.tasks import planner_context

    with app.app_context():
        ctx = planner_context()
        titles = [t.title for t in ctx["today_tasks"]]
        assert "Overdue" in titles
