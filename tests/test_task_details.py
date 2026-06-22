"""Task description + definition of done, and the details modal."""
from app.extensions import db
from app.models import Task


def _make(client, app, title="A task"):
    client.post("/tasks/", data={"title": title})
    with app.app_context():
        return Task.query.filter_by(title=title).first().id


def test_update_sets_description_and_definition_of_done(client, app):
    tid = _make(client, app)
    r = client.post(
        f"/tasks/{tid}",
        data={
            "title": "A task",
            "notes": "Some description text.",
            "definition_of_done": "Tests pass and it's deployed.",
            "priority": "2",
        },
    )
    assert r.status_code == 200
    # the response is the detail body, and the planner is asked to refresh
    assert r.headers.get("HX-Trigger") == "tasks-changed"
    assert b"Tests pass and it" in r.data
    with app.app_context():
        t = db.session.get(Task, tid)
        assert t.notes == "Some description text."
        assert t.definition_of_done == "Tests pass and it's deployed."
        assert t.priority == 2


def test_detail_opens_as_modal(client, app):
    tid = _make(client, app, "Modal task")
    r = client.get(f"/tasks/{tid}")
    assert r.status_code == 200
    body = r.data
    assert b"modal-backdrop" in body          # rendered as a modal
    assert b"task-modal-body" in body
    # the Comments / Files / Time tabs are always present
    assert b"dtab-comments" in body and b"dtab-files" in body and b"dtab-time" in body


def test_detail_shows_description_and_dod_when_set(client, app):
    tid = _make(client, app, "Filled task")
    client.post(
        f"/tasks/{tid}",
        data={"title": "Filled task", "notes": "Some notes.",
              "definition_of_done": "Shipped."},
    )
    body = client.get(f"/tasks/{tid}").data
    assert b"Description" in body
    assert b"Definition of done" in body


def test_no_subtasks_endpoint_or_parent():
    # parent_id is gone from the model entirely.
    assert not hasattr(Task, "parent_id")
    assert not hasattr(Task, "subtasks")


def test_definition_of_done_survives_export_import(client, app):
    tid = _make(client, app, "DoD task")
    client.post(
        f"/tasks/{tid}",
        data={"title": "DoD task", "definition_of_done": "Shipped."},
    )
    exported = client.get("/export.json").data

    from io import BytesIO

    client.post(
        "/import",
        data={"file": (BytesIO(exported), "b.json")},
        content_type="multipart/form-data",
    )
    with app.app_context():
        t = Task.query.filter_by(title="DoD task").first()
        assert t.definition_of_done == "Shipped."
