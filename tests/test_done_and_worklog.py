"""Done section on the planner, end-of-day, and the reports worklog timeline."""
from datetime import date, datetime, timedelta

from app.blueprints.reports import _gather
from app.blueprints.tasks import planner_context
from app.extensions import db
from app.models import Task, TimeEntry


def _make(client, app, title):
    client.post("/tasks/", data={"title": title})
    with app.app_context():
        return Task.query.filter_by(title=title).first().id


def test_done_tasks_go_to_done_section(client, app):
    tid = _make(client, app, "Finish me")
    client.post(f"/tasks/{tid}/plan-today")          # now in Today
    with app.app_context():
        ctx = planner_context()
        assert "Finish me" in [t.title for t in ctx["today_tasks"]]
        assert ctx["done_tasks"] == []

    client.post(f"/tasks/{tid}/toggle")              # mark done
    with app.app_context():
        ctx = planner_context()
        assert "Finish me" not in [t.title for t in ctx["today_tasks"]]
        assert "Finish me" in [t.title for t in ctx["done_tasks"]]


def test_completing_task_stops_its_running_timer(client, app):
    tid = _make(client, app, "Tracked + finished")
    client.post(f"/timers/start/{tid}")
    with app.app_context():
        assert TimeEntry.query.filter(TimeEntry.end_at.is_(None)).count() == 1

    client.post(f"/tasks/{tid}/toggle")  # mark done
    with app.app_context():
        # the timer for the completed task is closed
        assert TimeEntry.query.filter(TimeEntry.end_at.is_(None)).count() == 0
        entry = TimeEntry.query.filter_by(task_id=tid).first()
        assert entry.end_at is not None


def test_completing_task_leaves_other_tasks_timer_running(client, app):
    a = _make(client, app, "Other task")
    b = _make(client, app, "Done task")
    client.post(f"/timers/start/{a}")  # timer runs on A
    client.post(f"/tasks/{b}/toggle")  # complete B (not the tracked task)
    with app.app_context():
        running = TimeEntry.query.filter(TimeEntry.end_at.is_(None)).all()
        assert len(running) == 1 and running[0].task_id == a


def test_archive_done_archives_only_completed(client, app):
    today = date.today()
    yesterday = today - timedelta(days=1)
    with app.app_context():
        overdue = Task(title="Carried over", scheduled_date=yesterday)   # unfinished, past
        done = Task(title="Finished", scheduled_date=yesterday, done=True)  # done, past
        backlog = Task(title="Someday")                                   # unscheduled
        db.session.add_all([overdue, done, backlog])
        db.session.commit()
        oid, did, bid = overdue.id, done.id, backlog.id

    r = client.post("/tasks/archive-done")
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(Task, did).archived is True          # done -> archived
        assert db.session.get(Task, oid).archived is False          # unfinished untouched
        assert db.session.get(Task, oid).scheduled_date == yesterday  # not carried over
        assert db.session.get(Task, bid).archived is False          # backlog untouched
        ctx = planner_context()
        assert ctx["done_tasks"] == []


def test_worklog_groups_entries_by_day(client, app):
    tid = _make(client, app, "Tracked task")
    with app.app_context():
        # two entries on two different days
        d1 = datetime.combine(date.today() - timedelta(days=1), datetime.min.time()).replace(hour=9)
        d2 = datetime.combine(date.today(), datetime.min.time()).replace(hour=14)
        db.session.add(TimeEntry(task_id=tid, start_at=d1, end_at=d1 + timedelta(minutes=30)))
        db.session.add(TimeEntry(task_id=tid, start_at=d2, end_at=d2 + timedelta(minutes=45)))
        db.session.commit()

        data = _gather("week")
        worklog = data["worklog"]
        assert len(worklog) == 2
        # most recent day first
        assert worklog[0]["date"] == date.today()
        assert worklog[0]["total"] == 45 * 60
        assert worklog[0]["entries"][0]["title"] == "Tracked task"


def test_reports_page_renders_timeline(client, app):
    tid = _make(client, app, "Timeline task")
    with app.app_context():
        s = datetime.combine(date.today(), datetime.min.time()).replace(hour=10)
        db.session.add(TimeEntry(task_id=tid, start_at=s, end_at=s + timedelta(minutes=20)))
        db.session.commit()
    html = client.get("/reports/?period=week").data
    assert b"Worklog" in html
    assert b"timeline" in html
    assert b"Timeline task" in html


def test_period_navigation_shifts_range(client, app):
    from datetime import date as _date

    from app.blueprints.reports import _range_for
    with app.app_context():
        cur_start, cur_end = _range_for("week", 0)
        prev_start, prev_end = _range_for("week", -1)
        assert prev_start == cur_start - timedelta(weeks=1)
        assert prev_end == cur_end - timedelta(weeks=1)
        # month offset lands on the first of an earlier month
        m_start, _ = _range_for("month", -1)
        assert m_start.day == 1 and m_start < _date.today().replace(day=1)


def test_edit_worklog_entry_from_report(client, app):
    tid = _make(client, app, "Editable")
    with app.app_context():
        s = datetime.combine(date.today(), datetime.min.time()).replace(hour=10)
        db.session.add(TimeEntry(task_id=tid, start_at=s, end_at=s + timedelta(minutes=20)))
        db.session.commit()
        eid = TimeEntry.query.filter_by(task_id=tid).first().id

    r = client.post(
        f"/reports/entries/{eid}",
        data={"period": "week", "offset": "0",
              "start_at": "2026-06-24T09:00", "end_at": "2026-06-24T11:00",
              "note": "reworked"},
    )
    assert r.status_code == 200
    assert b'id="report-content"' in r.data
    with app.app_context():
        e = db.session.get(TimeEntry, eid)
        assert e.note == "reworked"
        assert e.duration_seconds == 2 * 60 * 60


def test_delete_worklog_entry_from_report(client, app):
    tid = _make(client, app, "Deletable")
    with app.app_context():
        s = datetime.combine(date.today(), datetime.min.time()).replace(hour=10)
        db.session.add(TimeEntry(task_id=tid, start_at=s, end_at=s + timedelta(minutes=20)))
        db.session.commit()
        eid = TimeEntry.query.filter_by(task_id=tid).first().id

    r = client.post(f"/reports/entries/{eid}/delete", data={"period": "week", "offset": "0"})
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(TimeEntry, eid) is None
