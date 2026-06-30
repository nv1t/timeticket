"""Global office clock — clock in/out, independent of tasks and Pomodoro."""
from datetime import timedelta

from app.extensions import db
from app.models import OfficeSession, PomodoroSession, Task, TimeEntry, utcnow


def _make_task(client, app, title="Office task"):
    client.post("/tasks/", data={"title": title})
    with app.app_context():
        return Task.query.filter_by(title=title).first().id


def _open_sessions(app):
    with app.app_context():
        return OfficeSession.query.filter(OfficeSession.end_at.is_(None)).all()


def test_clock_in_then_out(client, app):
    r = client.post("/office/clock-in")
    assert r.status_code == 200
    assert "tasks-changed" in r.headers.get("HX-Trigger", "")
    assert len(_open_sessions(app)) == 1

    client.post("/office/clock-out")
    with app.app_context():
        assert OfficeSession.query.filter(OfficeSession.end_at.is_(None)).count() == 0
        assert OfficeSession.query.count() == 1  # the session persists, now closed


def test_clock_in_is_idempotent(client, app):
    client.post("/office/clock-in")
    first = _open_sessions(app)[0].id
    client.post("/office/clock-in")  # already in -> no second open session
    open_now = _open_sessions(app)
    assert len(open_now) == 1 and open_now[0].id == first


def test_starting_task_timer_auto_clocks_in(client, app):
    tid = _make_task(client, app)
    assert _open_sessions(app) == []
    r = client.post(f"/timers/start/{tid}")
    assert "office-refresh" in r.headers.get("HX-Trigger", "")
    assert len(_open_sessions(app)) == 1


def test_starting_pomodoro_auto_clocks_in(client, app):
    client.post("/pomodoro/start", data={"kind": "work", "task_id": ""})
    assert len(_open_sessions(app)) == 1


def test_clock_out_does_not_stop_task_timer_or_pomodoro(client, app):
    tid = _make_task(client, app)
    client.post(f"/timers/start/{tid}")  # also auto-clocks-in + starts pomodoro
    client.post("/office/clock-out")
    with app.app_context():
        # the office clock is closed...
        assert OfficeSession.query.filter(OfficeSession.end_at.is_(None)).count() == 0
        # ...but the task timer and Pomodoro keep running, untouched.
        assert TimeEntry.query.filter(TimeEntry.end_at.is_(None)).count() == 1
        assert PomodoroSession.query.filter(PomodoroSession.end_at.is_(None)).count() == 1


def test_status_reports_running_state(client, app):
    assert client.get("/office/status").get_json() == {"running": False}
    client.post("/office/clock-in")
    data = client.get("/office/status").get_json()
    assert data["running"] is True and "start_at" in data


def test_today_summary_includes_office_time(client, app):
    client.post("/office/clock-in")
    r = client.get("/today/summary")
    assert r.status_code == 200
    assert b"office time" in r.data


def test_multiple_sessions_accumulate_into_today_total(client, app):
    from app.blueprints.office import office_seconds_on
    from datetime import date

    # Two finished sessions earlier today: 1h and 30m.
    with app.app_context():
        now = utcnow()
        db.session.add(OfficeSession(start_at=now - timedelta(hours=3),
                                     end_at=now - timedelta(hours=2)))       # 1h
        db.session.add(OfficeSession(start_at=now - timedelta(minutes=90),
                                     end_at=now - timedelta(minutes=60)))    # 30m
        db.session.commit()
        assert office_seconds_on(date.today()) == 90 * 60

    # Header shows the running total even while clocked out, and offers to
    # clock in again rather than starting from zero.
    html = client.get("/").get_data(as_text=True)
    assert 'data-base="5400"' in html
    assert "Clock in again" in html

    # Clocking back in keeps the finished total as the base for the live tick.
    client.post("/office/clock-in")
    html = client.get("/").get_data(as_text=True)
    assert 'data-base="5400"' in html and "data-start" in html


def test_office_time_independent_of_tracked(client, app):
    # Clocking in records presence but adds no per-task TimeEntry.
    client.post("/office/clock-in")
    with app.app_context():
        assert TimeEntry.query.count() == 0
        assert OfficeSession.query.count() == 1
