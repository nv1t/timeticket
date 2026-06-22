"""Task attachments: upload, list, download/view, and delete."""
import io
import os

from app.extensions import db
from app.models import Attachment, Task


def _make_task(app):
    with app.app_context():
        t = Task(title="With files")
        db.session.add(t)
        db.session.commit()
        return t.id


def test_upload_lists_and_stores_file(client, app):
    tid = _make_task(app)
    r = client.post(
        f"/tasks/{tid}/attachments",
        data={"file": (io.BytesIO(b"hello world"), "notes.txt")},
        content_type="multipart/form-data",
    )
    assert r.status_code == 200
    assert b"notes.txt" in r.data
    with app.app_context():
        att = Attachment.query.filter_by(task_id=tid).one()
        assert att.filename == "notes.txt"
        assert att.size == len(b"hello world")
        # original name is never used as the on-disk name
        assert att.stored_name != "notes.txt"
        path = os.path.join(app.config["DATA_DIR"], "attachments", att.stored_name)
        assert os.path.exists(path)


def test_urls_use_unguessable_token_not_id(client, app):
    tid = _make_task(app)
    client.post(
        f"/tasks/{tid}/attachments",
        data={"file": (io.BytesIO(b"x"), "a.bin")},
        content_type="multipart/form-data",
    )
    with app.app_context():
        att = Attachment.query.filter_by(task_id=tid).one()
        assert len(att.token) == 32 and att.token != str(att.id)
    # the sequential id is not a valid URL identifier
    assert client.get("/tasks/attachments/1").status_code == 404
    assert client.get("/tasks/attachments/nope").status_code == 404


def test_download_and_inline_view(client, app):
    tid = _make_task(app)
    client.post(
        f"/tasks/{tid}/attachments",
        data={"file": (io.BytesIO(b"plain text body"), "readme.txt")},
        content_type="multipart/form-data",
    )
    with app.app_context():
        tok = Attachment.query.filter_by(task_id=tid).one().token

    # default = download (attachment disposition)
    r = client.get(f"/tasks/attachments/{tok}")
    assert r.status_code == 200
    assert r.data == b"plain text body"
    assert "attachment" in r.headers["Content-Disposition"]
    assert r.headers["X-Content-Type-Options"] == "nosniff"

    # view=1 on a safe type renders inline and is sandboxed
    r = client.get(f"/tasks/attachments/{tok}?view=1")
    assert "attachment" not in r.headers["Content-Disposition"]
    assert "sandbox" in r.headers["Content-Security-Policy"]


def test_html_is_never_inlined(client, app):
    tid = _make_task(app)
    client.post(
        f"/tasks/{tid}/attachments",
        data={"file": (io.BytesIO(b"<script>alert(1)</script>"), "x.html")},
        content_type="multipart/form-data",
    )
    with app.app_context():
        tok = Attachment.query.filter_by(task_id=tid).one().token
    # even with view=1, an html type is forced to download
    r = client.get(f"/tasks/attachments/{tok}?view=1")
    assert "attachment" in r.headers["Content-Disposition"]


def test_delete_removes_row_and_file(client, app):
    tid = _make_task(app)
    client.post(
        f"/tasks/{tid}/attachments",
        data={"file": (io.BytesIO(b"bytes"), "a.bin")},
        content_type="multipart/form-data",
    )
    with app.app_context():
        att = Attachment.query.filter_by(task_id=tid).one()
        aid = att.id
        tok = att.token
        path = os.path.join(app.config["DATA_DIR"], "attachments", att.stored_name)
    assert os.path.exists(path)

    r = client.post(f"/tasks/attachments/{tok}/delete")
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(Attachment, aid) is None
    assert not os.path.exists(path)


def test_deleting_task_cascades_attachments(client, app):
    tid = _make_task(app)
    client.post(
        f"/tasks/{tid}/attachments",
        data={"file": (io.BytesIO(b"x"), "a.bin")},
        content_type="multipart/form-data",
    )
    with app.app_context():
        assert Attachment.query.filter_by(task_id=tid).count() == 1
        db.session.delete(db.session.get(Task, tid))
        db.session.commit()
        assert Attachment.query.filter_by(task_id=tid).count() == 0
