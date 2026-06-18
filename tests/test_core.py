import json
from io import BytesIO

from app.extensions import db
from app.models import Task, TimeEntry


def test_health(client):
    assert client.get("/healthz").get_json() == {"status": "ok"}


def test_task_crud(client, app):
    r = client.post("/tasks/", data={"title": "Buy milk", "estimate_minutes": "15"})
    assert r.status_code == 200
    assert b"Buy milk" in r.data
    with app.app_context():
        t = Task.query.filter_by(title="Buy milk").first()
        assert t is not None and t.estimate_minutes == 15
        tid = t.id

    # toggle done
    client.post(f"/tasks/{tid}/toggle")
    with app.app_context():
        assert db.session.get(Task, tid).done is True

    # update
    client.post(f"/tasks/{tid}", data={"title": "Buy oat milk", "priority": "2"})
    with app.app_context():
        assert db.session.get(Task, tid).title == "Buy oat milk"

    # archive (tasks are archived, not deleted)
    client.post(f"/tasks/{tid}/archive")
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t is not None and t.archived is True
    # restore
    client.post(f"/tasks/{tid}/unarchive")
    with app.app_context():
        assert db.session.get(Task, tid).archived is False


def test_tags_created_on_the_fly(client, app):
    client.post("/tasks/", data={"title": "Tagged", "tags": "work, urgent"})
    with app.app_context():
        t = Task.query.filter_by(title="Tagged").first()
        assert {tag.name for tag in t.tags} == {"work", "urgent"}


def test_single_active_timer(client, app):
    client.post("/tasks/", data={"title": "A"})
    client.post("/tasks/", data={"title": "B"})
    with app.app_context():
        ids = [t.id for t in Task.query.order_by(Task.id).all()]
    client.post(f"/timers/start/{ids[0]}")
    client.post(f"/timers/start/{ids[1]}")  # should stop the first
    with app.app_context():
        running = TimeEntry.query.filter(TimeEntry.end_at.is_(None)).all()
        assert len(running) == 1
        assert running[0].task_id == ids[1]
    status = client.get("/timers/status").get_json()
    assert status["running"] is True and status["task_id"] == ids[1]


def test_manual_time_entry(client, app):
    client.post("/tasks/", data={"title": "Manual"})
    with app.app_context():
        tid = Task.query.first().id
    client.post(
        f"/timers/task/{tid}/entries",
        data={"start_at": "2026-06-18T09:00", "end_at": "2026-06-18T10:00"},
    )
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.tracked_seconds == 3600


def test_pomodoro_links_task_and_tracks_time(client, app):
    client.post("/tasks/", data={"title": "Focus"})
    with app.app_context():
        tid = Task.query.first().id
    client.post("/pomodoro/start", data={"kind": "work", "task_id": str(tid)})
    status = client.get("/pomodoro/status").get_json()
    assert status["active"] and status["kind"] == "work"
    with app.app_context():
        assert TimeEntry.query.filter(TimeEntry.end_at.is_(None)).count() == 1
    client.post("/pomodoro/complete")
    with app.app_context():
        # work session closes its time entry on complete
        assert TimeEntry.query.filter(TimeEntry.end_at.is_(None)).count() == 0


def test_export_import_roundtrip(client, app):
    client.post("/tasks/", data={"title": "Keep me", "tags": "x"})
    exported = client.get("/export.json").data

    # wipe via import of an empty dataset, then restore
    client.post(
        "/import",
        data={"file": (BytesIO(json.dumps({"version": 1}).encode()), "empty.json")},
        content_type="multipart/form-data",
    )
    with app.app_context():
        assert Task.query.count() == 0

    client.post(
        "/import",
        data={"file": (BytesIO(exported), "backup.json")},
        content_type="multipart/form-data",
    )
    with app.app_context():
        t = Task.query.filter_by(title="Keep me").first()
        assert t is not None
        assert {tag.name for tag in t.tags} == {"x"}


def test_auth_gate(app):
    app.config["AUTH_PASSWORD"] = "secret"
    c = app.test_client()
    # protected route redirects to login
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    # healthz stays open for orchestration
    assert c.get("/healthz").status_code == 200
    # login then access
    c.post("/login", data={"username": "admin", "password": "secret"})
    assert c.get("/").status_code == 200
