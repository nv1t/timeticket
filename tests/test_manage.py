"""Manage page: projects & tags CRUD, plus project-name autocomplete resolution."""
from app.extensions import db
from app.models import Category, Project, Tag, Task


def test_manage_page_lists_projects_and_tags(client, app):
    with app.app_context():
        db.session.add(Project(name="Alpha", color="#111111"))
        db.session.add(Tag(name="beta", color="#222222"))
        db.session.commit()
    html = client.get("/manage/").data
    assert b"Projects" in html and b"Tags" in html
    assert b"Alpha" in html and b"beta" in html


def test_create_and_rename_project(client, app):
    client.post("/manage/projects", data={"name": "Work", "custom_color": "1", "color": "#4f46e5"})
    with app.app_context():
        p = Project.query.filter_by(name="Work").first()
        assert p is not None
        pid = p.id

    client.post(
        f"/manage/projects/{pid}",
        data={"name": "Job", "custom_color": "1", "color": "#ff0000"},
    )
    with app.app_context():
        p = db.session.get(Project, pid)
        assert p.name == "Job" and p.color == "#ff0000"


def _make_category(app, name="Kunden", color="#4f46e5"):
    with app.app_context():
        c = Category(name=name, color=color)
        db.session.add(c)
        db.session.commit()
        return c.id


def test_create_and_recolor_category(client, app):
    client.post("/manage/categories", data={"name": "Kunden", "color": "#ff0000"})
    with app.app_context():
        c = Category.query.filter_by(name="Kunden").first()
        assert c is not None and c.color == "#ff0000"
        cid = c.id

    client.post(f"/manage/categories/{cid}", data={"name": "Kunden", "color": "#00ff00"})
    with app.app_context():
        assert db.session.get(Category, cid).color == "#00ff00"


def test_create_project_with_category(client, app):
    cid = _make_category(app, "Kunden")
    client.post("/manage/projects", data={"name": "Acme Corp", "category_id": str(cid)})
    with app.app_context():
        p = Project.query.filter_by(name="Acme Corp").first()
        assert p.category_id == cid
        assert p.category.name == "Kunden"


def test_update_project_category(client, app):
    kunden = _make_category(app, "Kunden")
    intern = _make_category(app, "Intern")
    client.post("/manage/projects", data={"name": "Internal Tools", "category_id": str(kunden)})
    with app.app_context():
        pid = Project.query.filter_by(name="Internal Tools").first().id

    client.post(
        f"/manage/projects/{pid}",
        data={"name": "Internal Tools", "category_id": str(intern)},
    )
    with app.app_context():
        assert db.session.get(Project, pid).category_id == intern

    # clearing the field clears the category
    client.post(f"/manage/projects/{pid}", data={"name": "Internal Tools", "category_id": ""})
    with app.app_context():
        assert db.session.get(Project, pid).category_id is None


def test_project_inherits_category_color_unless_overridden(client, app):
    cid = _make_category(app, "Kunden", color="#ff0000")
    client.post("/manage/projects", data={"name": "Acme Corp", "category_id": str(cid)})
    with app.app_context():
        p = Project.query.filter_by(name="Acme Corp").first()
        assert p.color is None
        assert p.effective_color == "#ff0000"
        pid = p.id

    # explicit override wins over the category's color
    client.post(
        f"/manage/projects/{pid}",
        data={
            "name": "Acme Corp",
            "category_id": str(cid),
            "custom_color": "1",
            "color": "#00ff00",
        },
    )
    with app.app_context():
        p = db.session.get(Project, pid)
        assert p.color == "#00ff00"
        assert p.effective_color == "#00ff00"

    # unchecking "custom color" reverts to inheriting the category's color
    client.post(f"/manage/projects/{pid}", data={"name": "Acme Corp", "category_id": str(cid)})
    with app.app_context():
        p = db.session.get(Project, pid)
        assert p.color is None
        assert p.effective_color == "#ff0000"


def test_delete_category_uncategorizes_projects_without_touching_them(client, app):
    cid = _make_category(app, "Kunden")
    client.post("/manage/projects", data={"name": "Acme Corp", "category_id": str(cid)})
    with app.app_context():
        pid = Project.query.filter_by(name="Acme Corp").first().id

    client.post(f"/manage/categories/{cid}/delete")
    with app.app_context():
        assert db.session.get(Category, cid) is None
        p = db.session.get(Project, pid)
        assert p is not None
        assert p.category_id is None


def test_manage_page_lists_categories(client, app):
    _make_category(app, "Kunden")
    _make_category(app, "Intern")
    html = client.get("/manage/").data.decode()
    assert "Categories" in html
    assert "Kunden" in html and "Intern" in html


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
