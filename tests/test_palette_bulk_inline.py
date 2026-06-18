"""Command palette, inline rename, bulk actions, and search in notes/DoD."""
from app.extensions import db
from app.models import Task


def _mk(client, app, title, **form):
    client.post("/tasks/", data={"title": title, **form})
    with app.app_context():
        return Task.query.filter_by(title=title).first().id


def test_search_matches_notes_and_dod(client, app):
    _mk(client, app, "Alpha", notes="contains a needle in notes")
    _mk(client, app, "Beta", definition_of_done="needle in the dod")
    _mk(client, app, "Gamma")
    r = client.get("/tasks/search?q=needle")
    assert b"Alpha" in r.data and b"Beta" in r.data and b"Gamma" not in r.data


def test_command_json(client, app):
    _mk(client, app, "Find me")
    data = client.get("/tasks/command.json?q=find").get_json()
    assert len(data) == 1
    assert data[0]["title"] == "Find me"
    assert data[0]["url"].endswith(f"/tasks/{data[0]['id']}")


def test_inline_rename(client, app):
    tid = _mk(client, app, "Old name")
    r = client.post(f"/tasks/{tid}/rename", data={"title": "New name"})
    assert r.status_code == 200 and r.headers.get("HX-Trigger") == "tasks-changed"
    with app.app_context():
        assert db.session.get(Task, tid).title == "New name"
    # blank rename is ignored
    client.post(f"/tasks/{tid}/rename", data={"title": "   "})
    with app.app_context():
        assert db.session.get(Task, tid).title == "New name"


def test_bulk_actions(client, app):
    a = _mk(client, app, "A")
    b = _mk(client, app, "B")
    ids = [str(a), str(b)]

    client.post("/tasks/bulk", data={"action": "today", "ids[]": ids})
    with app.app_context():
        from datetime import date
        assert all(db.session.get(Task, int(i)).scheduled_date == date.today() for i in ids)

    client.post("/tasks/bulk", data={"action": "done", "ids[]": ids})
    with app.app_context():
        assert all(db.session.get(Task, int(i)).done for i in ids)

    client.post("/tasks/bulk", data={"action": "archive", "ids[]": ids})
    with app.app_context():
        assert all(db.session.get(Task, int(i)).archived for i in ids)
