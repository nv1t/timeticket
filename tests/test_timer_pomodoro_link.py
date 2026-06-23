"""Starting a task timer should also start a Pomodoro work session."""
from app.extensions import db
from app.models import PomodoroSession, Task, TimeEntry, set_setting


def _make_task(client, app, title="Focus task"):
    client.post("/tasks/", data={"title": title})
    with app.app_context():
        return Task.query.filter_by(title=title).first().id


def _active_sessions(app):
    with app.app_context():
        return PomodoroSession.query.filter(PomodoroSession.end_at.is_(None)).all()


def test_starting_timer_starts_work_pomodoro(client, app):
    tid = _make_task(client, app)
    r = client.post(f"/timers/start/{tid}")
    assert r.status_code == 200
    # the response asks htmx to refresh the Pomodoro panel (and planner)
    assert "pomodoro-refresh" in r.headers.get("HX-Trigger", "")

    active = _active_sessions(app)
    assert len(active) == 1
    assert active[0].kind == "work"
    assert active[0].task_id == tid


def test_stopping_timer_ends_pomodoro(client, app):
    tid = _make_task(client, app)
    client.post(f"/timers/start/{tid}")
    client.post("/timers/stop")

    assert _active_sessions(app) == []
    with app.app_context():
        # the time entry is closed too
        assert TimeEntry.query.filter(TimeEntry.end_at.is_(None)).count() == 0


def test_switching_tasks_keeps_the_pomodoro_running(client, app):
    a = _make_task(client, app, "Task A")
    b = _make_task(client, app, "Task B")
    client.post(f"/timers/start/{a}")
    first = _active_sessions(app)[0]
    first_id, first_start = first.id, first.start_at
    client.post(f"/timers/start/{b}")

    active = _active_sessions(app)
    assert len(active) == 1  # only one work session at a time
    assert active[0].task_id == b  # the task link moved
    # ...but the countdown did NOT restart: same session, same start time.
    assert active[0].id == first_id
    assert active[0].start_at == first_start


def test_setting_disables_the_link(client, app):
    with app.app_context():
        set_setting("link_timer_pomodoro", "0")
        db.session.commit()
    tid = _make_task(client, app)
    client.post(f"/timers/start/{tid}")
    assert _active_sessions(app) == []  # no Pomodoro started


def test_existing_pomodoro_for_same_task_is_kept(client, app):
    tid = _make_task(client, app)
    client.post(f"/timers/start/{tid}")
    first_id = _active_sessions(app)[0].id
    # starting again (e.g. via picker with plan) should not spawn a 2nd session
    client.post(f"/timers/start/{tid}?plan=1")
    active = _active_sessions(app)
    assert len(active) == 1 and active[0].id == first_id
