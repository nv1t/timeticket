"""Task comments: add, newest-first ordering, markdown, and delete."""
from app.extensions import db
from app.models import Comment, Task


def _make_task(app):
    with app.app_context():
        t = Task(title="Tracked")
        db.session.add(t)
        db.session.commit()
        return t.id


def test_add_comment(client, app):
    tid = _make_task(app)
    r = client.post(f"/tasks/{tid}/comments", data={"body": "started the **api**"})
    assert r.status_code == 200
    # markdown is rendered in the response
    assert b"<strong>api</strong>" in r.data
    with app.app_context():
        c = Comment.query.filter_by(task_id=tid).one()
        assert c.body == "started the **api**"  # stored verbatim as markdown


def test_blank_comment_is_ignored(client, app):
    tid = _make_task(app)
    client.post(f"/tasks/{tid}/comments", data={"body": "   "})
    with app.app_context():
        assert Comment.query.filter_by(task_id=tid).count() == 0


def test_newest_comment_first(client, app):
    tid = _make_task(app)
    client.post(f"/tasks/{tid}/comments", data={"body": "first"})
    client.post(f"/tasks/{tid}/comments", data={"body": "second"})
    r = client.get(f"/tasks/{tid}/comments")
    body = r.data.decode()
    assert body.index("second") < body.index("first")
    with app.app_context():
        assert [c.body for c in db.session.get(Task, tid).comments] == ["second", "first"]


def test_delete_comment_by_token(client, app):
    tid = _make_task(app)
    client.post(f"/tasks/{tid}/comments", data={"body": "to remove"})
    with app.app_context():
        c = Comment.query.filter_by(task_id=tid).one()
        tok, cid = c.token, c.id
        assert len(tok) == 32 and tok != str(cid)
    # sequential id is not a valid delete identifier
    assert client.post(f"/tasks/comments/{cid}/delete").status_code == 404
    r = client.post(f"/tasks/comments/{tok}/delete")
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(Comment, cid) is None


def test_deleting_task_cascades_comments(client, app):
    tid = _make_task(app)
    client.post(f"/tasks/{tid}/comments", data={"body": "x"})
    with app.app_context():
        assert Comment.query.filter_by(task_id=tid).count() == 1
        db.session.delete(db.session.get(Task, tid))
        db.session.commit()
        assert Comment.query.filter_by(task_id=tid).count() == 0
