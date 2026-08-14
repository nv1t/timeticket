"""Server-side auto-start: fires scheduled tasks without any client involved."""
from datetime import date, time, timedelta

from app.extensions import db
from app.models import Task, TimeEntry, utcnow


def _due_task(app, **overrides):
    with app.app_context():
        now = utcnow()
        kwargs = dict(
            title="Standup",
            kind="task",
            auto_start=True,
            scheduled_date=now.date(),
            scheduled_time=(now - timedelta(minutes=1)).time(),
        )
        kwargs.update(overrides)
        t = Task(**kwargs)
        db.session.add(t)
        db.session.commit()
        return t.id


def test_tick_starts_a_due_scheduled_task(client, app):
    from app.scheduler import _tick

    tid = _due_task(app)
    with app.app_context():
        _tick()
        entry = TimeEntry.query.filter_by(task_id=tid, end_at=None).first()
        assert entry is not None
        task = db.session.get(Task, tid)
        assert task.last_auto_start_at is not None


def test_tick_does_not_refire_the_same_instant(client, app):
    from app.scheduler import _tick

    tid = _due_task(app)
    with app.app_context():
        _tick()
        TimeEntry.query.filter_by(task_id=tid).delete()  # simulate it having been stopped
        db.session.commit()
        _tick()
        assert TimeEntry.query.filter_by(task_id=tid).count() == 0


def test_tick_skips_schedules_missed_by_more_than_the_grace_window(client, app):
    from app.scheduler import _tick

    tid = _due_task(
        app,
        scheduled_date=date.today() - timedelta(days=1),
        scheduled_time=time(9, 0),
    )
    with app.app_context():
        _tick()
        assert TimeEntry.query.filter_by(task_id=tid).count() == 0


def test_tick_stops_an_overrun_meeting(client, app):
    with app.app_context():
        t = Task(title="Sync", kind="meeting", estimate_minutes=15)
        db.session.add(t)
        db.session.flush()
        db.session.add(
            TimeEntry(task_id=t.id, start_at=utcnow() - timedelta(minutes=20))
        )
        db.session.commit()
        tid = t.id

    from app.scheduler import _tick

    with app.app_context():
        _tick()
        entry = TimeEntry.query.filter_by(task_id=tid).first()
        assert entry.end_at is not None


def test_tick_leaves_a_meeting_running_when_auto_stop_is_off(client, app):
    with app.app_context():
        t = Task(title="Sync", kind="meeting", estimate_minutes=15, auto_stop_meeting=False)
        db.session.add(t)
        db.session.flush()
        db.session.add(
            TimeEntry(task_id=t.id, start_at=utcnow() - timedelta(minutes=20))
        )
        db.session.commit()
        tid = t.id

    from app.scheduler import _tick

    with app.app_context():
        _tick()
        entry = TimeEntry.query.filter_by(task_id=tid).first()
        assert entry.end_at is None
