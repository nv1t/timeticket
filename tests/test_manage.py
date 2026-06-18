"""Manage page: projects & tags CRUD, plus project-name autocomplete resolution."""
from app.extensions import db
from app.models import Project, Tag, Task


def test_manage_page_lists_projects_and_tags(client, app):
    with app.app_context():
        db.session.add(Project(name="Alpha", color="#111111"))
        db.session.add(Tag(name="beta", color="#222222"))
        db.session.commit()
    html = client.get("/manage/").data
    assert b"Projects" in html and b"Tags" in html
    assert b"Alpha" in html and b"beta" in html


def test_create_and_rename_project(client, app):
    client.post("/manage/projects", data={"name": "Work", "color": "#4f46e5"})
    with app.app_context():
        p = Project.query.filter_by(name="Work").first()
        assert p is not None
        pid = p.id

    client.post(f"/manage/projects/{pid}", data={"name": "Job", "color": "#ff0000"})
    with app.app_context():
        p = db.session.get(Project, pid)
        assert p.name == "Job" and p.color == "#ff0000"


def test_project_has_no_delete_route(client, app):
    client.post("/manage/projects", data={"name": "X"})
    with app.app_context():
        pid = Project.query.filter_by(name="X").first().id
    # the old delete endpoint is gone
    assert client.post(f"/manage/projects/{pid}/delete").status_code == 404


def test_archive_project_cascades_to_tasks_and_restores(client, app):
    client.post("/manage/projects", data={"name": "Sunset"})
    with app.app_context():
        pid = Project.query.filter_by(name="Sunset").first().id
        t1 = Task(title="t1", project_id=pid)
        t2 = Task(title="t2", project_id=pid)
        db.session.add_all([t1, t2])
        db.session.commit()
        ids = [t1.id, t2.id]

    client.post(f"/manage/projects/{pid}/archive")
    with app.app_context():
        assert db.session.get(Project, pid).archived is True
        assert all(db.session.get(Task, i).archived for i in ids)  # tasks archived too
        # project no longer offered in autocomplete
        assert "Sunset" not in [
            p.name for p in Project.query.filter_by(archived=False)
        ]

    client.post(f"/manage/projects/{pid}/unarchive")
    with app.app_context():
        assert db.session.get(Project, pid).archived is False
        assert not any(db.session.get(Task, i).archived for i in ids)  # tasks restored


def test_task_has_no_delete_route(client, app):
    client.post("/tasks/", data={"title": "keep"})
    with app.app_context():
        tid = Task.query.filter_by(title="keep").first().id
    assert client.delete(f"/tasks/{tid}").status_code in (404, 405)
    with app.app_context():
        assert db.session.get(Task, tid) is not None  # still there


def test_create_and_delete_tag_unlinks_from_tasks(client, app):
    client.post("/manage/tags", data={"name": "urgent", "color": "#ef4444"})
    with app.app_context():
        tag = Tag.query.filter_by(name="urgent").first()
        task = Task(title="tagged")
        task.tags = [tag]
        db.session.add(task)
        db.session.commit()
        tagid, taskid = tag.id, task.id

    client.post(f"/manage/tags/{tagid}/delete")
    with app.app_context():
        assert db.session.get(Tag, tagid) is None
        assert db.session.get(Task, taskid).tags == []


def test_task_project_by_name_creates_and_links(client, app):
    # create via the new name-based project field
    client.post("/tasks/", data={"title": "Named project task", "project": "Marketing"})
    with app.app_context():
        t = Task.query.filter_by(title="Named project task").first()
        assert t.project is not None and t.project.name == "Marketing"
        # editing to an existing project by name reuses it (no duplicate)
        tid = t.id
    client.post(f"/tasks/{tid}", data={"title": "Named project task", "project": "marketing"})
    with app.app_context():
        assert Project.query.filter(Project.name.ilike("marketing")).count() == 1
