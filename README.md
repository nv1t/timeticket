# TimeTicket

A self-hosted to-do app with built-in **time tracking**, **Pomodoro**, **planning** and **reporting**.
Server-rendered Flask + htmx, a SQLite database, and a single Docker container. Your data stays
on your machine.

---

## Quick start (Docker, data stored locally)

The app keeps its SQLite database in a **local `./data` folder** in the project (bind-mounted into
the container), so your data is right there on disk — easy to see, back up, and move.

```bash
# 1. create the local data directory (writable by the container's non-root user)
mkdir -p data && chmod 777 data

# 2. set a secret key
cp .env.example .env
# edit .env and set SECRET_KEY, or generate one:
#   python -c "import secrets; print('SECRET_KEY=' + secrets.token_hex(32))" >> .env

# 3. build and start
./start.sh --rebuild        # convenience wrapper (handles Compose v1/v2)
# …or directly:
#   docker compose up -d --build     # Compose v2
#   docker-compose up -d --build     # Compose v1
```

Open **http://localhost:8000**.

Your database lives at **`./data/data.db`** (plus `-wal`/`-shm` while running).

> **Permissions note:** the container runs as a non-root user (uid 10001). The `chmod 777 data`
> in step 1 lets it write to the bind-mounted folder. If you skip it, Docker may create `./data`
> as root and the app won't be able to write.

### The `start.sh` helper

```bash
./start.sh             # start (build only if the image is missing)
./start.sh --rebuild   # rebuild the image, then (re)start
./start.sh logs        # follow logs
./start.sh stop        # stop + remove the container (your ./data is kept)
```

It auto-detects Docker Compose v2 (`docker compose`) or the legacy v1 (`docker-compose`),
generates a `.env` with a random `SECRET_KEY` on first run, and waits for the app to become healthy.

---

## Desktop app (Windows & Linux)

For sharing with someone who doesn't want to run Docker, TimeTicket can also be packaged as a
single native binary — a background Flask server plus a native window (no browser tab, no
terminal). See **[desktop/README.md](desktop/README.md)** for details; short version:

- **Just want the binary?** Grab it from the latest run of the *Build desktop app* GitHub Actions
  workflow (or push a `desktop-v*` tag to trigger one) — `TimeTicket.exe` for Windows,
  `TimeTicket` for Linux.
- **Build it yourself:**
  ```bash
  pip install -r desktop/requirements.txt
  pyinstaller desktop/timeticket.spec
  ```
  (Linux needs `libgtk-3-dev libwebkit2gtk-4.1-dev` installed first; PyInstaller doesn't
  cross-compile, so build on the OS you're targeting.)

Data is stored per-user, no Docker/database setup needed:

| OS      | Data directory                                                    |
|---------|---------------------------------------------------------------------|
| Windows | `%LOCALAPPDATA%\TimeTicket`                                          |
| Linux   | `$XDG_DATA_HOME/TimeTicket` (usually `~/.local/share/TimeTicket`)   |
| macOS   | `~/Library/Application Support/TimeTicket`                          |

---

## Configuration

All config is via environment variables (see `.env.example`):

| Variable           | Default            | Purpose                                                       |
|--------------------|--------------------|---------------------------------------------------------------|
| `SECRET_KEY`       | *(insecure)*       | Flask session signing key — **set this**.                     |
| `DATA_DIR`         | `/data`            | Where `data.db` lives (the `./data` bind mount in Docker).    |
| `DATABASE_URL`     | sqlite in DATA_DIR | Override the full SQLAlchemy URL if you want.                 |
| `AUTH_PASSWORD_HASH`| *(unset)*         | Hashed password (preferred). Setting it (or `AUTH_PASSWORD`) requires login. |
| `AUTH_PASSWORD`    | *(unset)*          | Plaintext password (used only if no hash is set).             |
| `AUTH_USERNAME`    | `admin`            | Login username when auth is enabled.                          |
| `APPLICATION_ROOT` | `/`                | Subpath when running behind a reverse proxy.                  |

To require a login on an exposed instance, set a password — either a hash (preferred) or plaintext:

```bash
# generate a hash for AUTH_PASSWORD_HASH
python -c "from werkzeug.security import generate_password_hash as h; print(h('your-password'))"
```

Passwords are verified with a constant-time hash check, and all forms/requests are CSRF-protected
(the token is sent automatically with every htmx request).

---

## Backup & restore

Because everything is one SQLite file in a local folder:

- **Back up:** copy `./data/data.db` (stop the app first, or use
  `sqlite3 data/data.db ".backup data/backup.db"` for a consistent copy while running).
- **Export / import:** Settings → *Export JSON* gives a full dump; *Import* restores it
  (replaces all current data).
- **Move to another machine:** copy the whole `./data` folder.

---

## Features

- **Tasks** — create / edit / archive (never deleted), description + definition of done, due &
  scheduled dates, priority, estimates, tags, projects, recurring tasks, reminders.
- **Planner** — Today / Upcoming / Backlog / Done sections; drag to reorder/reschedule;
  **🌅 Start a new day** carries unfinished tasks forward and archives completed ones.
- **Board** — a Kanban view with drag-between-columns.
- **Time tracking** — one-click start/stop (server-held), manual entries, an always-visible
  "currently tracking" bar, tracked-vs-estimate.
- **Pomodoro** — configurable durations, auto-linked to the active task, sound + desktop alerts.
- **Reports** — KPIs, daily activity chart, worklog timeline, project breakdown, estimate-vs-actual,
  custom date range, CSV export.
- **Attachments** — upload files to a task, view safe types inline or download them
  (stored under `./data/attachments`).
- **Markdown** — description and definition of done render as sanitized markdown.
- **Quick-add language** — `Buy milk @Project #tag p1 tomorrow ~30m every week`.
- **Command palette** (⌘K / Ctrl-K) — `>` for commands, `#` for tasks; inline rename
  (double-click); Ctrl-click for bulk actions; full-text search (title, notes, definition of done).
- **Project templates**, **dark/light theme**, **keyboard shortcuts** (`?`), responsive + mobile.

---

## Development (without Docker)

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
pip install pytest ruff

export SECRET_KEY=dev DATA_DIR=./data
python wsgi.py                       # dev server with reload at http://localhost:8000
# or for production: gunicorn --bind 0.0.0.0:8000 wsgi:app

pytest          # run the test suite
ruff check .    # lint
```

Optionally load demo data:

```bash
python -m app.seed
```

---

## Schema migrations

The app creates/updates the schema automatically on startup (`create_all` + lightweight column
backfill), so first run and most upgrades need nothing. Migrations are also tracked with Alembic:

```bash
flask --app wsgi:app db migrate -m "describe change"
flask --app wsgi:app db upgrade
```

---

## Stack

Flask · Jinja2 + htmx (server-rendered, no build step) · SQLite (WAL) · gunicorn · Docker.
Vendored htmx + Sortable.js, hand-written CSS — no npm.
