from datetime import date, timedelta

from app.models import Project, Tag, Task
from app.quickparse import parse_quick_add

TODAY = date(2026, 6, 18)  # a Thursday


def test_plain_title():
    p = parse_quick_add("Just a task", today=TODAY)
    assert p.title == "Just a task"
    assert p.project is None and p.tags == [] and p.due_date is None


def test_project_and_tags():
    p = parse_quick_add("Email client @Work #urgent #email", today=TODAY)
    assert p.title == "Email client"
    assert p.project == "Work"
    assert p.tags == ["urgent", "email"]


def test_quoted_multiword_project_and_tag():
    p = parse_quick_add('Plan trip @"Summer Holiday" #"to do"', today=TODAY)
    assert p.project == "Summer Holiday"
    assert p.tags == ["to do"]
    assert p.title == "Plan trip"


def test_priority():
    assert parse_quick_add("Task p1", today=TODAY).priority == 3
    assert parse_quick_add("Task p2", today=TODAY).priority == 2
    assert parse_quick_add("Task p4", today=TODAY).priority == 0
    # "p1x" is not a bare priority token, so it stays in the title
    parsed = parse_quick_add("Ship p1x", today=TODAY)
    assert parsed.priority is None and parsed.title == "Ship p1x"


def test_estimate_forms():
    assert parse_quick_add("Task ~30m", today=TODAY).estimate_minutes == 30
    assert parse_quick_add("Task ~2h", today=TODAY).estimate_minutes == 120
    assert parse_quick_add("Task ~1h30m", today=TODAY).estimate_minutes == 90
    assert parse_quick_add("Task ~45", today=TODAY).estimate_minutes == 45


def test_dates_relative():
    assert parse_quick_add("x today", today=TODAY).due_date == TODAY
    assert parse_quick_add("x tomorrow", today=TODAY).due_date == TODAY + timedelta(days=1)
    assert parse_quick_add("x in 3 days", today=TODAY).due_date == TODAY + timedelta(days=3)
    assert parse_quick_add("x in 2 weeks", today=TODAY).due_date == TODAY + timedelta(weeks=2)


def test_dates_weekday_next_occurrence():
    # Thursday 2026-06-18 -> next Friday is the 19th
    assert parse_quick_add("x fri", today=TODAY).due_date == date(2026, 6, 19)
    # same weekday rolls to next week
    assert parse_quick_add("x thursday", today=TODAY).due_date == date(2026, 6, 25)


def test_dates_explicit():
    assert parse_quick_add("x 2026-07-01", today=TODAY).due_date == date(2026, 7, 1)
    assert parse_quick_add("x jul 1", today=TODAY).due_date == date(2026, 7, 1)
    assert parse_quick_add("x 1 jul", today=TODAY).due_date == date(2026, 7, 1)


def test_everything_together():
    p = parse_quick_add("Write report @Work #writing p1 tomorrow ~1h", today=TODAY)
    assert p.title == "Write report"
    assert p.project == "Work"
    assert p.tags == ["writing"]
    assert p.priority == 3
    assert p.estimate_minutes == 60
    assert p.due_date == TODAY + timedelta(days=1)


# --- integration through the create route -----------------------------------

def test_quick_add_route_creates_structured_task(client, app):
    r = client.post(
        "/tasks/",
        data={"quick": "1", "title": "Call dentist @Health #phone p2 tomorrow ~15m"},
    )
    assert r.status_code == 200
    assert b"Call dentist" in r.data
    with app.app_context():
        t = Task.query.filter_by(title="Call dentist").first()
        assert t is not None
        assert t.priority == 2
        assert t.estimate_minutes == 15
        # a natural date plans *when* to work on it -> scheduled_date
        assert t.scheduled_date == date.today() + timedelta(days=1)
        assert t.project is not None and t.project.name == "Health"
        assert {tag.name for tag in t.tags} == {"phone"}
        # project + tag were created on the fly
        assert Project.query.filter_by(name="Health").count() == 1
        assert Tag.query.filter_by(name="phone").count() == 1


def test_explicit_fields_win_over_parsed(client, app):
    client.post("/tasks/projects", data={"name": "Explicit"})
    with app.app_context():
        pid = Project.query.filter_by(name="Explicit").first().id
    client.post(
        "/tasks/",
        data={
            "quick": "1",
            "title": "Task @Parsed",
            "project_id": str(pid),
            "due_date": "2026-12-25",
        },
    )
    with app.app_context():
        t = Task.query.filter_by(title="Task").first()
        assert t.project_id == pid  # explicit beats parsed @Parsed
        assert t.due_date == date(2026, 12, 25)


def test_non_quick_post_does_not_parse(client, app):
    # Without quick=1 the title is taken verbatim (back-compat for edit flows).
    client.post("/tasks/", data={"title": "Buy #thing @now"})
    with app.app_context():
        t = Task.query.filter_by(title="Buy #thing @now").first()
        assert t is not None
        assert t.project is None and t.tags == []
