"""Reports: tag/task breakdowns and project/tag filtering."""
from datetime import date, datetime, timedelta

from app.blueprints.reports import _gather
from app.extensions import db
from app.models import Category, Project, Tag, Task, TimeEntry


def _seed(app):
    """Acme project; 'Spec' (deep) tracked 2h, 'Email' (admin+deep) tracked 1h."""
    with app.app_context():
        p = Project(name="Acme")
        db.session.add(p)
        db.session.flush()
        deep, admin = Tag(name="deep"), Tag(name="admin")
        spec = Task(title="Spec", project_id=p.id)
        spec.tags = [deep]
        email = Task(title="Email", project_id=p.id)
        email.tags = [admin, deep]
        db.session.add_all([deep, admin, spec, email])
        db.session.flush()
        base = datetime.combine(date.today(), datetime.min.time()).replace(hour=10)
        db.session.add(TimeEntry(task_id=spec.id, start_at=base, end_at=base + timedelta(hours=2)))
        db.session.add(TimeEntry(task_id=email.id, start_at=base, end_at=base + timedelta(hours=1)))
        db.session.commit()
        return {"project": p.id, "deep": deep.id, "admin": admin.id}


def _rows(rows):
    return {r["name"]: r["secs"] for r in rows}


def test_time_by_tag_counts_each_tag(client, app):
    _seed(app)
    with app.app_context():
        tags = _rows(_gather("day")["tag_rows"])
    # 'deep' is on both tasks (2h + 1h); 'admin' only on Email (1h).
    assert tags["deep"] == 3 * 3600
    assert tags["admin"] == 1 * 3600


def test_top_tasks_ranked_by_time(client, app):
    _seed(app)
    with app.app_context():
        top = _gather("day")["top_tasks"]
    assert [(r["title"], r["secs"]) for r in top] == [
        ("Spec", 2 * 3600),
        ("Email", 1 * 3600),
    ]


def test_untagged_time_bucketed(client, app):
    tid = None
    with app.app_context():
        t = Task(title="Loose")
        db.session.add(t)
        db.session.flush()
        base = datetime.combine(date.today(), datetime.min.time()).replace(hour=9)
        db.session.add(TimeEntry(task_id=t.id, start_at=base, end_at=base + timedelta(minutes=30)))
        db.session.commit()
        tags = _rows(_gather("day")["tag_rows"])
    assert tags.get("Untagged") == 30 * 60


def test_time_by_category_partitions_by_project_category(client, app):
    with app.app_context():
        kunden_cat = Category(name="Kunden")
        intern_cat = Category(name="Intern")
        db.session.add_all([kunden_cat, intern_cat])
        db.session.flush()
        kunden = Project(name="Acme Corp", category_id=kunden_cat.id)
        intern = Project(name="Ops", category_id=intern_cat.id)
        uncategorized = Project(name="Sandbox")
        db.session.add_all([kunden, intern, uncategorized])
        db.session.flush()
        billable = Task(title="Billable work", project_id=kunden.id)
        internal = Task(title="Internal work", project_id=intern.id)
        loose = Task(title="No category", project_id=uncategorized.id)
        db.session.add_all([billable, internal, loose])
        db.session.flush()
        base = datetime.combine(date.today(), datetime.min.time()).replace(hour=9)
        db.session.add(
            TimeEntry(task_id=billable.id, start_at=base, end_at=base + timedelta(hours=7))
        )
        db.session.add(
            TimeEntry(task_id=internal.id, start_at=base, end_at=base + timedelta(hours=3))
        )
        db.session.add(
            TimeEntry(task_id=loose.id, start_at=base, end_at=base + timedelta(hours=1))
        )
        db.session.commit()
        categories = _rows(_gather("day")["category_rows"])
    assert categories["Kunden"] == 7 * 3600
    assert categories["Intern"] == 3 * 3600
    assert categories["Uncategorized"] == 1 * 3600


def test_taskless_time_falls_into_uncategorized(client, app):
    with app.app_context():
        t = Task(title="No project at all")
        db.session.add(t)
        db.session.flush()
        base = datetime.combine(date.today(), datetime.min.time()).replace(hour=9)
        db.session.add(TimeEntry(task_id=t.id, start_at=base, end_at=base + timedelta(minutes=20)))
        db.session.commit()
        categories = _rows(_gather("day")["category_rows"])
    assert categories.get("Uncategorized") == 20 * 60


def test_filter_by_tag_narrows_total(client, app):
    ids = _seed(app)
    with app.app_context():
        assert _gather("day", tag_id=ids["deep"])["total"] == 3 * 3600
        assert _gather("day", tag_id=ids["admin"])["total"] == 1 * 3600


def test_filter_by_project_narrows_total(client, app):
    ids = _seed(app)
    with app.app_context():
        # everything is in Acme -> full 3h
        assert _gather("day", project_id=ids["project"])["total"] == 3 * 3600
        # a project with no entries -> nothing
        empty = Project(name="Empty")
        db.session.add(empty)
        db.session.commit()
        assert _gather("day", project_id=empty.id)["total"] == 0


def test_report_page_renders_filter_controls(client, app):
    _seed(app)
    html = client.get("/reports/?period=day").get_data(as_text=True)
    assert "All projects" in html and "All tags" in html
    assert "Time by tag" in html and "Top tasks" in html


def test_filtered_page_shows_clear_and_persists_in_links(client, app):
    ids = _seed(app)
    html = client.get(f"/reports/?period=day&tag_id={ids['deep']}").get_data(as_text=True)
    assert "✕ Clear" in html
    # period tabs keep the active filter so navigation doesn't drop it
    assert f"tag_id={ids['deep']}" in html
