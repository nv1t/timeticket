"""TimeTicket application factory."""
from __future__ import annotations

import os

from flask import Flask, jsonify, redirect, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import Config
from .extensions import csrf, db, migrate


def create_app(config_object: type[Config] = Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_object)

    os.makedirs(app.config["DATA_DIR"], exist_ok=True)

    # Trust reverse-proxy headers (Traefik/Caddy/nginx).
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)

    from . import models  # noqa: F401  (register models)
    from .blueprints import auth, main, manage, office, pomodoro, reports, tasks, timers

    app.register_blueprint(main.bp)
    app.register_blueprint(auth.bp)
    app.register_blueprint(tasks.bp)
    app.register_blueprint(timers.bp)
    app.register_blueprint(pomodoro.bp)
    app.register_blueprint(office.bp)
    app.register_blueprint(reports.bp)
    app.register_blueprint(manage.bp)

    _register_auth_gate(app)
    _register_jinja_helpers(app)

    # Create tables on first run. Migrations (alembic) handle upgrades.
    # Skipped while generating migrations so autogenerate sees an empty DB.
    if os.environ.get("TIMETICKET_SKIP_CREATE") != "1":
        with app.app_context():
            _init_db()

    # Auto-start scheduled tasks server-side, independent of any browser tab
    # (background tabs get their JS timers throttled/suspended). Skip in tests
    # (would leak a thread per app fixture) and in the Werkzeug reloader's
    # non-serving parent/monitor process.
    if not app.config.get("TESTING") and (
        not app.debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true"
    ):
        from . import scheduler

        scheduler.start(app)

    @app.get("/healthz")
    def healthz():
        return jsonify(status="ok")

    return app


def _init_db() -> None:
    """First-run schema creation + WAL, tolerant of multiple workers racing.

    Each gunicorn worker runs the factory; ``create_all`` is not atomic across
    processes, so two workers can both pass its existence check and then race on
    CREATE TABLE. We only create when the schema is absent and swallow the
    benign "already exists" error if we lose the race.
    """
    from sqlalchemy.exc import OperationalError

    _enable_wal()
    # create_all is idempotent (only builds missing tables), so it also picks
    # up tables added in newer versions on an existing database.
    try:
        db.create_all()
    except OperationalError as exc:  # another worker created it first
        if "already exists" not in str(exc):
            raise
    _ensure_columns()


def _ensure_columns() -> None:
    """Add columns added in newer versions to an existing SQLite database.

    The app creates the schema with ``create_all`` on first run; this brings
    older databases up to date for simple additive columns without requiring a
    manual ``flask db upgrade``.
    """
    from sqlalchemy import inspect

    if db.engine.url.get_backend_name() != "sqlite":
        return
    inspector = inspect(db.engine)
    additions = {
        "task": {
            "definition_of_done": "TEXT DEFAULT ''",
            "recurrence": "VARCHAR(20) DEFAULT ''",
            "reminder_at": "DATETIME",
            "kind": "VARCHAR(20) DEFAULT 'task'",
            "auto_start": "BOOLEAN DEFAULT 0",
            "scheduled_time": "TIME",
            "recurrence_interval": "INTEGER DEFAULT 1",
            "recurrence_weekdays": "VARCHAR(20) DEFAULT ''",
            "last_auto_start_at": "DATETIME",
            "auto_stop_meeting": "BOOLEAN DEFAULT 1",
        },
        "project": {"archived": "BOOLEAN DEFAULT 0", "category_id": "INTEGER"},
        "attachment": {"token": "VARCHAR(32)"},
    }
    project_had_string_category = False
    if inspector.has_table("project"):
        project_cols = {c["name"] for c in inspector.get_columns("project")}
        project_had_string_category = "category" in project_cols and "category_id" not in project_cols
    with db.engine.begin() as conn:
        for table, cols in additions.items():
            if not inspector.has_table(table):
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            for column, ddl in cols.items():
                if column not in existing:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        # token is unique on fresh DBs (create_all); match that on upgraded ones.
        if inspector.has_table("attachment"):
            conn.exec_driver_sql(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_attachment_token "
                "ON attachment(token)"
            )
        # One-time upgrade from the old free-text project.category string to
        # a proper Category row (with its own color) + project.category_id.
        # The old column is left in place (unused) rather than dropped —
        # SQLite DROP COLUMN needs a table rebuild this lightweight path
        # doesn't do; `flask db upgrade` handles that properly instead.
        if project_had_string_category:
            names = conn.exec_driver_sql(
                "SELECT DISTINCT category FROM project WHERE category IS NOT NULL AND category != ''"
            ).fetchall()
            for (name,) in names:
                row = conn.exec_driver_sql(
                    "SELECT id FROM category WHERE name = ?", (name,)
                ).fetchone()
                if row:
                    cat_id = row[0]
                else:
                    conn.exec_driver_sql(
                        "INSERT INTO category (name, color) VALUES (?, '#4f46e5')", (name,)
                    )
                    cat_id = conn.exec_driver_sql(
                        "SELECT id FROM category WHERE name = ?", (name,)
                    ).fetchone()[0]
                conn.exec_driver_sql(
                    "UPDATE project SET category_id = ? WHERE category = ?", (cat_id, name)
                )


def _enable_wal() -> None:
    """Enable SQLite WAL mode for better read/write concurrency."""
    if db.engine.url.get_backend_name() == "sqlite":
        with db.engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA journal_mode=WAL;")
            conn.exec_driver_sql("PRAGMA synchronous=NORMAL;")


def _register_auth_gate(app: Flask) -> None:
    @app.before_request
    def require_login():
        if not (app.config.get("AUTH_PASSWORD") or app.config.get("AUTH_PASSWORD_HASH")):
            return None  # single-user, zero-auth mode
        if request.endpoint in {"auth.login", "static", "main.healthz"}:
            return None
        if request.path in {"/healthz"}:
            return None
        if request.endpoint == "static":
            return None
        if session.get("authed"):
            return None
        return redirect(url_for("auth.login", next=request.path))


def _register_jinja_helpers(app: Flask) -> None:
    from datetime import date

    from .models import Project, Tag, all_settings

    from .blueprints.office import clock_context

    @app.context_processor
    def inject_globals():
        settings = all_settings()
        return {
            "settings": settings,
            "office_clock": clock_context(),
            "theme": settings.get("theme", "dark"),
            "auth_enabled": bool(
                app.config.get("AUTH_PASSWORD") or app.config.get("AUTH_PASSWORD_HASH")
            ),
            "today": date.today(),
            "ac_projects": [
                p.name for p in Project.query.filter_by(archived=False).order_by(Project.name)
            ],
            "ac_tags": [t.name for t in Tag.query.order_by(Tag.name)],
        }

    from .mdrender import render_markdown
    app.add_template_filter(render_markdown, "md")

    from .localtime import to_local

    @app.template_filter("localtime")
    def localtime(dt, fmt: str = "%Y-%m-%d %H:%M") -> str:
        """Render a stored (naive-UTC) datetime in the viewer's local time."""
        local = to_local(dt)
        return local.strftime(fmt) if local else ""

    @app.template_filter("fmt_duration")
    def fmt_duration(seconds: int | None) -> str:
        seconds = int(seconds or 0)
        h, rem = divmod(seconds, 3600)
        m, s = divmod(rem, 60)
        if h:
            return f"{h}h {m:02d}m"
        if m:
            return f"{m}m {s:02d}s"
        return f"{s}s"
