"""Project templates: markdown parsing and instantiation into a project."""
from app.extensions import db
from app.models import Project, ProjectTemplate, Tag, Task
from app.projecttemplate import parse_project_template

SAMPLE = """\
# Website revamp

intro text that is ignored

- [ ] Audit current site #research p1 ~2h
  desc: Note what works and what doesn't
  dod: Findings documented
- [ ] Wireframes #design p2
- [x] Pick a domain #ops
"""


def test_parse_template_name_and_tasks():
    name, tasks = parse_project_template(SAMPLE)
    assert name == "Website revamp"
    assert len(tasks) == 3

    t0 = tasks[0]
    assert t0.title == "Audit current site"
    assert t0.tags == ["research"]
    assert t0.priority == 3            # p1 -> high
    assert t0.estimate_minutes == 120  # ~2h
    assert t0.notes == "Note what works and what doesn't"
    assert t0.definition_of_done == "Findings documented"

    assert tasks[1].title == "Wireframes" and tasks[1].priority == 2
    assert tasks[2].title == "Pick a domain"  # [x] checkbox stripped


def test_template_crud(client, app):
    client.post("/manage/templates", data={"name": "Sprint", "content": "# Sprint\n- [ ] Plan\n"})
    with app.app_context():
        tmpl = ProjectTemplate.query.filter_by(name="Sprint").first()
        assert tmpl is not None
        tid = tmpl.id

    client.post(
        f"/manage/templates/{tid}",
        data={"name": "Sprint v2", "content": "# Sprint\n- [ ] Plan\n- [ ] Build\n"},
    )
    with app.app_context():
        assert db.session.get(ProjectTemplate, tid).name == "Sprint v2"

    client.post(f"/manage/templates/{tid}/delete")
    with app.app_context():
        assert db.session.get(ProjectTemplate, tid) is None


def test_use_template_creates_project_with_tasks(client, app):
    with app.app_context():
        tmpl = ProjectTemplate(name="Launch", content=SAMPLE)
        db.session.add(tmpl)
        db.session.commit()
        tid = tmpl.id

    r = client.post(f"/manage/templates/{tid}/use", data={"project_name": "Big Launch"})
    assert r.status_code == 204
    assert r.headers.get("HX-Redirect")  # sent to Today

    with app.app_context():
        proj = Project.query.filter_by(name="Big Launch").first()
        assert proj is not None
        tasks = Task.query.filter_by(project_id=proj.id).all()
        assert {t.title for t in tasks} == {"Audit current site", "Wireframes", "Pick a domain"}
        # tags created and linked
        assert Tag.query.filter_by(name="research").first() is not None
        audit = next(t for t in tasks if t.title == "Audit current site")
        assert audit.definition_of_done == "Findings documented"
        assert audit.scheduled_date is None  # lands in the backlog


def test_use_modal_renders(client, app):
    with app.app_context():
        tmpl = ProjectTemplate(name="T", content="# T\n- [ ] a\n- [ ] b\n")
        db.session.add(tmpl)
        db.session.commit()
        tid = tmpl.id
    html = client.get(f"/manage/templates/{tid}/use").data
    assert b"New project from" in html
    assert b"2 task" in html
