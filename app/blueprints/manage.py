"""Manage projects and tags — list, rename, recolor, delete."""
from __future__ import annotations

from flask import Blueprint, abort, make_response, render_template, request, url_for

from ..colors import random_color
from ..extensions import db
from ..models import Category, Project, ProjectTemplate, Tag
from ..projecttemplate import parse_project_template

bp = Blueprint("manage", __name__, url_prefix="/manage")

EXAMPLE_TEMPLATE = """\
# New project

- [ ] Kick-off & scope @planning p1 ~1h
  desc: Define what we're building and why.
  dod: Scope doc shared and agreed.
- [ ] Set things up @setup ~30m
- [ ] First milestone @build p2
- [ ] Review & wrap up @review
"""


def _projects():
    return Project.query.filter_by(archived=False).order_by(Project.name).all()


def _categories():
    return Category.query.order_by(Category.name).all()


def _tags():
    return Tag.query.order_by(Tag.name).all()


def _projects_section():
    return render_template(
        "partials/manage_projects.html",
        projects=_projects(),
        categories=_categories(),
        new_project_color=random_color(),
    )


def _categories_section():
    return render_template(
        "partials/manage_categories.html",
        categories=_categories(),
        new_category_color=random_color(),
    )


def _tags_section():
    return render_template(
        "partials/manage_tags.html", tags=_tags(), new_tag_color=random_color()
    )


def _templates():
    return ProjectTemplate.query.order_by(ProjectTemplate.name).all()


def _templates_section():
    return render_template("partials/manage_templates.html", templates=_templates())


def _archived_section():
    from ..models import Task

    return render_template(
        "partials/manage_archived.html",
        archived_projects=Project.query.filter_by(archived=True).order_by(Project.name).all(),
        archived_tasks=Task.query.filter_by(archived=True).order_by(Task.id.desc()).all(),
    )


@bp.get("/")
def index():
    from ..models import Task

    return render_template(
        "manage.html",
        projects=_projects(),
        categories=_categories(),
        tags=_tags(),
        templates=_templates(),
        archived_projects=Project.query.filter_by(archived=True).order_by(Project.name).all(),
        archived_tasks=Task.query.filter_by(archived=True).order_by(Task.id.desc()).all(),
        new_project_color=random_color(),
        new_category_color=random_color(),
        new_tag_color=random_color(),
    )


def _catalog_changed():
    """Refresh the active + archived project lists (they live in two places)."""
    resp = make_response("", 204)
    resp.headers["HX-Trigger"] = "catalog-changed"
    return resp


# ------------------------------------------------------------------ projects

@bp.get("/projects")
def projects_fragment():
    return _projects_section()


@bp.get("/archived")
def archived_fragment():
    return _archived_section()


def _category_id_or_none(raw: str | None) -> int | None:
    return int(raw) if raw and raw.isdigit() else None


@bp.post("/projects")
def create_project():
    name = (request.form.get("name") or "").strip()
    if name and not Project.query.filter(db.func.lower(Project.name) == name.lower()).first():
        db.session.add(
            Project(
                name=name,
                # A custom color is only saved when the checkbox is checked
                # (and so the disabled <input type=color> was submitted) —
                # otherwise the project inherits its category's color.
                color=request.form.get("color") if request.form.get("custom_color") else None,
                category_id=_category_id_or_none(request.form.get("category_id")),
            )
        )
        db.session.commit()
    return _catalog_changed()


@bp.post("/projects/<int:project_id>")
def update_project(project_id: int):
    proj = db.session.get(Project, project_id) or abort(404)
    name = (request.form.get("name") or "").strip()
    if name:
        proj.name = name
    # The edit row always submits both color-related fields together (the
    # disabled <input type=color> is simply omitted when "custom color"
    # isn't checked), so this is unconditional — an absent "custom_color"
    # means "clear the override", not "leave it untouched".
    proj.color = request.form.get("color") if request.form.get("custom_color") else None
    proj.category_id = _category_id_or_none(request.form.get("category_id"))
    db.session.commit()
    return _catalog_changed()


@bp.post("/projects/<int:project_id>/archive")
def archive_project(project_id: int):
    """Projects are archived, never deleted — and all their tasks go with them."""
    proj = db.session.get(Project, project_id) or abort(404)
    proj.archived = True
    for task in proj.tasks:
        task.archived = True
    db.session.commit()
    return _catalog_changed()


@bp.post("/projects/<int:project_id>/unarchive")
def unarchive_project(project_id: int):
    proj = db.session.get(Project, project_id) or abort(404)
    proj.archived = False
    for task in proj.tasks:  # restore the tasks that were archived with it
        task.archived = False
    db.session.commit()
    return _catalog_changed()


@bp.post("/tasks/<int:task_id>/unarchive")
def unarchive_task(task_id: int):
    from ..models import Task

    task = db.session.get(Task, task_id) or abort(404)
    task.archived = False
    db.session.commit()
    return _catalog_changed()


# ----------------------------------------------------------------- categories

@bp.get("/categories")
def categories_fragment():
    return _categories_section()


@bp.post("/categories")
def create_category():
    name = (request.form.get("name") or "").strip()
    if name and not Category.query.filter(db.func.lower(Category.name) == name.lower()).first():
        db.session.add(Category(name=name, color=request.form.get("color") or random_color()))
        db.session.commit()
    return _catalog_changed()


@bp.post("/categories/<int:category_id>")
def update_category(category_id: int):
    cat = db.session.get(Category, category_id) or abort(404)
    name = (request.form.get("name") or "").strip()
    if name:
        cat.name = name
    if request.form.get("color"):
        cat.color = request.form["color"]
    db.session.commit()
    return _catalog_changed()


@bp.post("/categories/<int:category_id>/delete")
def delete_category(category_id: int):
    """Deleting a category un-categorizes its projects rather than touching
    them — a category is just a label, never something projects depend on."""
    cat = db.session.get(Category, category_id) or abort(404)
    for proj in Project.query.filter_by(category_id=cat.id):
        proj.category_id = None
    db.session.delete(cat)
    db.session.commit()
    return _catalog_changed()


# ---------------------------------------------------------------------- tags

@bp.post("/tags")
def create_tag():
    name = (request.form.get("name") or "").strip()
    if name and not Tag.query.filter(db.func.lower(Tag.name) == name.lower()).first():
        db.session.add(Tag(name=name, color=request.form.get("color") or random_color()))
        db.session.commit()
    return _tags_section()


@bp.post("/tags/<int:tag_id>")
def update_tag(tag_id: int):
    tag = db.session.get(Tag, tag_id) or abort(404)
    name = (request.form.get("name") or "").strip()
    if name:
        tag.name = name
    if request.form.get("color"):
        tag.color = request.form["color"]
    db.session.commit()
    return _tags_section()


@bp.post("/tags/<int:tag_id>/delete")
def delete_tag(tag_id: int):
    tag = db.session.get(Tag, tag_id) or abort(404)
    db.session.delete(tag)  # association rows are removed automatically
    db.session.commit()
    return _tags_section()


# ----------------------------------------------------------------- templates

@bp.get("/templates/new")
def new_template_modal():
    blank = ProjectTemplate(name="", content=EXAMPLE_TEMPLATE)
    return render_template("partials/template_editor.html", template=blank, is_new=True)


@bp.get("/templates/<int:template_id>/edit")
def edit_template_modal(template_id: int):
    tmpl = db.session.get(ProjectTemplate, template_id) or abort(404)
    return render_template("partials/template_editor.html", template=tmpl, is_new=False)


@bp.post("/templates")
def create_template():
    name = (request.form.get("name") or "").strip() or "Untitled template"
    db.session.add(ProjectTemplate(name=name, content=request.form.get("content", "")))
    db.session.commit()
    return _templates_section()


@bp.post("/templates/<int:template_id>")
def update_template(template_id: int):
    tmpl = db.session.get(ProjectTemplate, template_id) or abort(404)
    tmpl.name = (request.form.get("name") or "").strip() or tmpl.name
    tmpl.content = request.form.get("content", tmpl.content)
    db.session.commit()
    return _templates_section()


@bp.post("/templates/<int:template_id>/delete")
def delete_template(template_id: int):
    tmpl = db.session.get(ProjectTemplate, template_id) or abort(404)
    db.session.delete(tmpl)
    db.session.commit()
    return _templates_section()


@bp.get("/templates/<int:template_id>/use")
def use_template_modal(template_id: int):
    tmpl = db.session.get(ProjectTemplate, template_id) or abort(404)
    default_name, tasks = parse_project_template(tmpl.content)
    return render_template(
        "partials/template_use.html",
        template=tmpl,
        default_name=default_name or tmpl.name,
        task_count=len(tasks),
    )


@bp.post("/templates/<int:template_id>/use")
def use_template(template_id: int):
    """Create a project from the template and add its tasks (to the backlog)."""
    from .tasks import _get_or_create_project, _get_or_create_tag

    tmpl = db.session.get(ProjectTemplate, template_id) or abort(404)
    default_name, tasks = parse_project_template(tmpl.content)
    project_name = (request.form.get("project_name") or "").strip() or default_name or tmpl.name

    from ..models import Task

    project = _get_or_create_project(project_name)
    for t in tasks:
        task = Task(
            title=t.title,
            notes=t.notes,
            definition_of_done=t.definition_of_done,
            priority=t.priority,
            estimate_minutes=t.estimate_minutes,
            project_id=project.id,
        )
        task.tags = [_get_or_create_tag(n) for n in t.tags]
        db.session.add(task)
    db.session.commit()

    # Send the user to Today to see the freshly created backlog tasks.
    resp = make_response("", 204)
    resp.headers["HX-Redirect"] = url_for("main.index")
    return resp
