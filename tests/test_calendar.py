"""Calendar day view: rendering and drag-and-drop scheduling."""
from datetime import date, timedelta

from app.extensions import db
from app.models import Task


def _make(client, title="Design Review"):
    client.post("/tasks/", data={"title": title})
    with client.application.app_context():
        return Task.query.filter_by(title=title).first().id


def test_calendar_renders_default_today(client, app):
    r = client.get("/calendar")
    assert r.status_code == 200
    assert b"cal-nav" in r.data
    assert b"cal-grid" in r.data


def test_calendar_renders_specific_date(client, app):
    target = date(2026, 8, 20)
    r = client.get(f"/calendar?date={target.isoformat()}")
    assert r.status_code == 200
    assert b"Thursday, Aug 20" in r.data


def test_calendar_move_backlog_to_hour_sets_date_and_time(client, app):
    tid = _make(client)
    target = date.today() + timedelta(days=2)
    client.post(
        "/tasks/calendar/move",
        data={"hour": "9", "date": target.isoformat(), "ids[]": [str(tid)]},
    )
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.scheduled_date == target
        assert t.scheduled_time.strftime("%H:%M") == "09:00"


def test_calendar_move_supports_15_minute_slots(client, app):
    tid = _make(client)
    target = date.today() + timedelta(days=2)
    client.post(
        "/tasks/calendar/move",
        data={"hour": "9", "minute": "45", "date": target.isoformat(), "ids[]": [str(tid)]},
    )
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.scheduled_time.strftime("%H:%M") == "09:45"


def test_calendar_move_to_unscheduled_clears_time_keeps_date(client, app):
    tid = _make(client)
    today = date.today()
    client.post(
        "/tasks/calendar/move",
        data={"hour": "14", "date": today.isoformat(), "ids[]": [str(tid)]},
    )
    client.post(
        "/tasks/calendar/move",
        data={"hour": "", "date": today.isoformat(), "ids[]": [str(tid)]},
    )
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.scheduled_date == today
        assert t.scheduled_time is None


def test_calendar_move_to_backlog_clears_date_and_time(client, app):
    tid = _make(client)
    today = date.today()
    client.post(
        "/tasks/calendar/move",
        data={"hour": "10", "date": today.isoformat(), "ids[]": [str(tid)]},
    )
    client.post(
        "/tasks/calendar/move",
        data={"hour": "backlog", "date": today.isoformat(), "ids[]": [str(tid)]},
    )
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.scheduled_date is None
        assert t.scheduled_time is None


def test_calendar_only_shows_tasks_for_viewed_day(client, app):
    tid = _make(client, "Only today")
    today = date.today()
    tomorrow = today + timedelta(days=1)
    client.post(
        "/tasks/calendar/move",
        data={"hour": "9", "date": today.isoformat(), "ids[]": [str(tid)]},
    )
    assert b"Only today" in client.get(f"/calendar?date={today.isoformat()}").data
    assert b"Only today" not in client.get(f"/calendar?date={tomorrow.isoformat()}").data


# ------------------------------------------------------- duration prompt

def test_duration_prompt_renders_task_title(client, app):
    tid = _make(client, "Untimed Task")
    r = client.get(f"/tasks/{tid}/duration-prompt?hour=9&minute=0&date=2026-08-20")
    assert r.status_code == 200
    assert b"Untimed Task" in r.data
    assert b"duration-presets" in r.data


def test_schedule_duration_preset_sets_estimate_and_places_task(client, app):
    tid = _make(client)
    today = date.today()
    client.post(
        f"/tasks/{tid}/schedule-duration",
        data={"preset_minutes": "90", "hour": "9", "minute": "30", "date": today.isoformat()},
    )
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.estimate_minutes == 90
        assert t.scheduled_date == today
        assert t.scheduled_time.strftime("%H:%M") == "09:30"


def test_schedule_duration_custom_minutes_wins_over_preset(client, app):
    tid = _make(client)
    today = date.today()
    client.post(
        f"/tasks/{tid}/schedule-duration",
        data={"custom_minutes": "37", "preset_minutes": "90", "hour": "9", "date": today.isoformat()},
    )
    with app.app_context():
        assert db.session.get(Task, tid).estimate_minutes == 37


def test_schedule_duration_skip_leaves_estimate_unset_but_still_schedules(client, app):
    tid = _make(client)
    today = date.today()
    client.post(
        f"/tasks/{tid}/schedule-duration",
        data={"skip": "1", "hour": "11", "date": today.isoformat()},
    )
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.estimate_minutes is None
        assert t.scheduled_time.strftime("%H:%M") == "11:00"


def test_calendar_card_spans_multiple_slots_for_long_estimate(client, app):
    tid = _make(client, "Long Meeting")
    today = date.today()
    client.post(
        f"/tasks/{tid}/schedule-duration",
        data={"preset_minutes": "60", "hour": "9", "minute": "0", "date": today.isoformat()},
    )
    html = client.get(f"/calendar?date={today.isoformat()}").data.decode()
    assert "cal-card-tall" in html
    assert "height:" in html


def test_overlapping_cards_laid_out_in_columns_not_stacked(client, app):
    """Two tasks with a real duration at the exact same time must not fully
    overlap each other — each gets its own column width/offset."""
    tid_a = _make(client, "Task A")
    tid_b = _make(client, "Task B")
    today = date.today()
    for tid in (tid_a, tid_b):
        client.post(
            f"/tasks/{tid}/schedule-duration",
            data={"preset_minutes": "60", "hour": "9", "minute": "0", "date": today.isoformat()},
        )
    html = client.get(f"/calendar?date={today.isoformat()}").data.decode()
    assert "width: calc(" in html
    assert "/ 2)" in html
