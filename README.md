# ⏱ TimeTicket

A self-hosted todo app with built-in **time tracking** and **Pomodoro**, inspired by
[Super Productivity](https://github.com/johannesjo/super-productivity) and
[TimeTagger](https://github.com/almarklein/timetagger).

Server-rendered, no build step, owns its own data. One container, one SQLite file.

**Stack:** Python + Flask · Jinja2 + htmx · SQLite (WAL) · gunicorn · Docker.

---

## Features (MVP shipped)

- **Tasks** — create / edit / delete, mark done, notes, due & scheduled dates,
  priority, estimates, tags (color), projects, **sub-tasks**, archive, search & filter.
- **Time tracking** — one-click start/stop timer with **server-held state** (survives
  reloads and works across devices), single active timer enforced, manual time entries,
  tracked-vs-estimate progress, per-task entry log.
- **Pomodoro** — configurable work / short / long break, start/stop, linked to the active
  task so focus time auto-tracks, completed-today count, sound + desktop notification.
- **Reports** — day / week / month totals, by-project and by-day breakdowns, estimate vs
  actual.
- **Live clocks** — a tiny JS clock ticks in the header and Pomodoro panel; the server
  holds the authoritative start time (htmx can't self-tick).
- **Drag-and-drop** reordering (Sortable.js).
- **Dark / light theme**, responsive desktop + mobile.
- **Data portability** — full JSON export and import/restore.
- **Optional auth** — zero-config single-user by default; set a password to gate an
  exposed instance.
- Reverse-proxy friendly (Traefik/Caddy/nginx, subpath via `APPLICATION_ROOT`),
  healthcheck endpoint, non-root container.

---

## Quick start (Docker)

```bash
cp .env.example .env          # then set SECRET_KEY
docker compose up -d --build
```

Open <http://localhost:8000>. Your data lives in the `timeticket-data` named volume
(`/data/data.db` inside the container).

### Run locally (no Docker)

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY=dev DATA_DIR=./data
flask --app wsgi:app db upgrade        # apply migrations (or it auto-creates on first run)
gunicorn --bind 0.0.0.0:8000 wsgi:app  # production
# or: python wsgi.py                   # dev server with reload
```

Optionally seed demo data for a populated first run:

```bash
python -m app.seed
```

---

## Configuration

All config is environment-variable based (see `.env.example`):

| Variable           | Default        | Purpose                                              |
|--------------------|----------------|------------------------------------------------------|
| `SECRET_KEY`       | *(insecure)*   | Flask session signing key — **set this**.            |
| `DATA_DIR`         | `./data`       | Directory holding `data.db`.                         |
| `DATABASE_URL`     | sqlite in DATA_DIR | Override the full SQLAlchemy URL.                |
| `AUTH_PASSWORD`    | *(unset)*      | If set, login is required. Unset = single-user mode. |
| `AUTH_USERNAME`    | `admin`        | Login username when auth is enabled.                 |
| `APPLICATION_ROOT` | `/`            | Subpath when behind a reverse proxy.                 |

---

## Data, backup & restore

The whole database is a single SQLite file at `DATA_DIR/data.db`.

- **Backup:** copy/snapshot `data.db` (WAL mode is on; a live copy is fine for casual
  backups, or run `sqlite3 data.db ".backup backup.db"` for a consistent one).
- **Export/Import:** Settings → *Export JSON* gives a full dump; *Import* restores it
  (replaces all current data).

---

## Schema migrations

Schema changes are managed with Alembic (Flask-Migrate). On first run the app
auto-creates the schema; for upgrades:

```bash
flask --app wsgi:app db migrate -m "describe change"   # generate
flask --app wsgi:app db upgrade                         # apply
```

---

## Development

```bash
pip install -r requirements.txt
pip install pytest ruff
pytest          # tests
ruff check .    # lint
```

## Roadmap

The MVP (every ⭐ item in `TODO.md`) is implemented. Post-MVP ideas — recurring tasks,
natural-language quick-add, idle detection, charts, CSV/PDF export, multi-user, OIDC,
calendar/ICS, webhooks, PWA offline — are tracked in `TODO.md`.
