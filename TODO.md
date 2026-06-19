# TimeTicket — Feature & Build TODO

A self-hosted todo app with built-in time tracking and Pomodoro, inspired by
[Super Productivity](https://github.com/johannesjo/super-productivity) and
[TimeTagger](https://github.com/almarklein/timetagger).
Runs in Docker, single-binary or compose stack, owns its own data.

**Stack:** Python + Flask backend · Jinja2 + htmx (server-rendered, backend-driven UI) · SQLite database.

Legend: `[ ]` todo · `[~]` in progress · `[x]` done · ⭐ MVP must-have

> **Build status (2026-06-18):** MVP shipped. Every ⭐ item below is implemented and
> tested — run `docker compose up -d --build` or see `README.md`. Many non-⭐ items came
> along for free (priority, tags, projects, estimates, archive, search, drag-drop,
> reports, notifications). Remaining unchecked items are post-MVP.

---

## 0. Project Setup & Architecture
- [x] ⭐ Web framework: **Flask** (simple, htmx-friendly, Jinja2 built in)
- [x] ⭐ App factory pattern + Blueprints (tasks, timers, pomodoro, reports, auth, main)
- [x] ⭐ Templating: Jinja2 server-rendered partials returned to htmx swaps
- [x] ⭐ WSGI server for production (gunicorn) in the container
- [x] ⭐ DB layer: SQLite via SQLAlchemy (Flask-SQLAlchemy); WAL mode enabled
- [x] ⭐ Migrations tool (Alembic via Flask-Migrate); auto-create on first run
- [x] ⭐ Dependency tooling (uv-friendly); `requirements.txt` + `pyproject.toml`
- [x] ⭐ Repo scaffolding: `app/` (routes, models, templates, static), `tests/`
- [x] ⭐ Vendor htmx + Sortable + minimal hand-written CSS (no build step / no npm)
- [x] ⭐ `Dockerfile` (multi-stage, slim image, non-root user, HEALTHCHECK)
- [x] ⭐ `docker-compose.yml` (single app service + named volume for the SQLite file)
- [x] Environment-variable based config (`.env` / compose env)
- [x] Persistent data volume for `data.db` + clear "where is my data" docs
- [x] Healthcheck endpoint for container orchestration (`/healthz`)
- [x] Reverse-proxy friendly (ProxyFix + `APPLICATION_ROOT` subpath support)
- [ ] CI: lint (ruff), test (pytest), build image, publish to registry (GHCR)
- [ ] Versioned releases + changelog

## 1. Core Todo / Task Management
- [x] ⭐ Create / edit / delete tasks
- [x] ⭐ Mark task done / undone
- [x] ⭐ Task fields: title, description (markdown), **definition of done**, created/updated dates
- [x] ⭐ Due dates + scheduled dates
- [x] Task details open in a modal (edit description / definition of done there)
- [~] ⭐ ~~Sub-tasks / checklists~~ — removed by design; tasks use a description + definition of done instead
- [x] Priority levels
- [x] Tags / labels (color-coded, created on the fly; autocomplete in task forms)
- [x] Projects / workspaces to group tasks (autocomplete in task forms)
- [x] Manage page — rename / recolor projects & tags; **archive** (never delete) projects & tasks, archiving a project cascades to its tasks, with a restore area
- [x] Project templates — markdown-defined task sets; spin up a new project from a template
- [x] Estimates (time budget per task)
- [x] Recurring / repeating tasks (daily/weekly/monthly; completing spawns the next)
- [x] Drag-and-drop reordering
- [x] Reminders / notifications (per-task reminder time → browser notification)
- [ ] Attachments or links on a task
- [x] Quick-add with natural language parsing (`#project @tag p1 tomorrow ~30m`)
- [x] Archive completed tasks
- [x] Done section on the planner + "New day" (carry unfinished tasks into today, archive completed)
- [x] Search & filter (title, notes & definition-of-done; by tag, project, status)
- [x] Command palette (⌘K) · inline title rename (double-click) · Ctrl-click bulk actions

## 2. Time Tracking
- [x] ⭐ Start / stop a timer on a task (one active timer at a time, enforced)
- [x] ⭐ Manual time entry (add/edit/delete a time block after the fact)
- [x] ⭐ Track total time spent per task vs. estimate (progress bar)
- [x] Multiple time entries per task with start/end timestamps
- [~] Edit / split / merge time records (edit + delete done; split/merge TODO)
- [ ] Tag-based time tracking (time attributed to tags, not just tasks)
- [ ] Idle detection / "you've been away" prompt
- [x] Timeline / day view of tracked time (scrollable worklog timeline in reports)
- [x] Running timer persists across reload / device (server holds timer state)
- [x] Live-updating timer/Pomodoro countdown — JS clock over server-authoritative time
- [x] Worklog view (chronological "when you worked on what" timeline in reports)

## 3. Pomodoro
- [x] ⭐ Configurable work / short break / long break durations
- [~] ⭐ Start/pause/skip Pomodoro session (start/stop/complete done; pause TODO)
- [x] ⭐ Link Pomodoro session to the active task (auto-track time)
- [ ] Auto-start next session option (setting exists; chaining TODO)
- [ ] Long break after N pomodoros (interval setting exists; auto-selection TODO)
- [x] Sound / desktop notification on session end
- [x] Count completed pomodoros per day
- [ ] "Focus mode" — distraction-free fullscreen current task

## 4. Reports & Statistics
- [x] Daily / weekly / monthly time summaries (KPI cards + daily column chart)
- [x] Time per project breakdown (donut + bars); tag breakdown TODO
- [x] Estimate vs. actual accuracy (over/under bars)
- [~] Pomodoro / productivity streaks (pomodoros + tasks-done KPIs; streaks TODO)
- [~] Export reports — CSV done; PDF TODO
- [x] Filterable report range (Day/Week/Month + custom from–to date picker)

## 5. Accounts, Auth & Multi-user
- [x] ⭐ Single-user mode that works with zero auth setup
- [x] ⭐ Optional login (username/password) for exposed instances — hashed password + CSRF protection
- [ ] Multi-user with per-user data isolation
- [ ] OIDC / reverse-proxy auth header support (Authelia, Authentik)
- [ ] API tokens for integrations
- [x] Session management / logout

## 6. Data, Sync & Portability
- [x] ⭐ Full data export (JSON) and import
- [x] ⭐ Sync across devices via the server (server-rendered = always source of truth)
- [x] Backup / restore docs — for SQLite this is just copying/snapshotting `data.db`
- [ ] Migration from Super Productivity / Toggl / Clockify export
- [ ] JSON REST endpoints for third-party clients (alongside the htmx HTML routes)
- [ ] (Optional, later) Offline support via PWA/service worker — heavier lift with server-rendered htmx

## 7. UI / UX (htmx, server-rendered)
- [x] ⭐ Base layout + Jinja2 partials designed for htmx swaps (`hx-get`/`hx-post`/`hx-target`)
- [x] ⭐ Responsive web UI (desktop + mobile browser), plain hand-written CSS
- [x] ⭐ Dark / light theme
- [x] Inline edit / add tasks without full page reload (htmx swaps)
- [x] Optimistic-ish UX: loading indicators (`hx-indicator`), toast on save
- [x] Keyboard shortcuts (Space/S/T/R/D/?/Esc) + task-list nav (j/k/x/e/Enter)
- [x] Today / planner view as the default landing page
- [x] Sidebar nav layout; mobile-friendly icon bar
- [x] Always-visible "currently tracking" bar (task · live timer · stop)
- [x] "Today at a glance" summary; collapsible Pomodoro
- [x] Colored due dates (overdue / due-today); clickable tag & project badges to filter
- [x] Friendly empty state; compact density mode
- [x] Drag-and-drop reordering (htmx + Sortable.js)
- [x] Kanban / board view (Today/Upcoming/Backlog/Done columns, drag to move)
- [ ] Calendar view
- [ ] Accessibility (keyboard nav, contrast, ARIA)
- [ ] i18n / localization scaffolding (Jinja2 + gettext/babel)

## 8. Integrations (nice-to-have / later)
- [ ] Calendar import (ICS) to show events alongside tasks
- [ ] Webhooks on task/timer events
- [ ] Git / issue-tracker import (GitHub/GitLab/Jira)
- [ ] CalDAV or Nextcloud Tasks sync
- [ ] Browser extension / quick-add bookmarklet

## 9. Quality & Ops
- [x] Unit + integration tests for core logic (timers, tasks, pomodoro, export/import, auth)
- [ ] E2E tests for critical flows
- [ ] Logging + log levels
- [ ] Metrics endpoint (optional Prometheus)
- [ ] Rate limiting on API
- [~] Security review — CSRF protection + hashed passwords done; broader review TODO
- [x] Documentation: install, config, backup (see `README.md`); API docs TODO
- [x] Demo / seed data for first-run experience (`python -m app.seed`)

---

## Suggested MVP scope (first milestone)
Ship a usable self-hosted app with just the ⭐ items:
1. Python + Flask + Jinja2 + htmx + SQLite, served by gunicorn in Docker + compose with a persistent volume
2. CRUD tasks with notes, due dates, sub-tasks, tags/projects (htmx inline edit)
3. Start/stop timer (server-held state) + manual time entry, time-vs-estimate
4. Pomodoro with configurable durations linked to active task, live countdown via JS/SSE
5. Optional single login + JSON export/import
6. Responsive UI with dark/light theme

Everything else is post-MVP.

---

## Stack notes / open decisions
- **Framework:** Flask (chosen) — app factory + Blueprints, Jinja2 templates, gunicorn in prod.
- **Live ticking:** htmx is request-driven and can't self-update a countdown. Use a tiny JS clock for display and let the server hold the authoritative start time; use SSE or polling only if cross-device live sync is wanted.
- **Single binary feel:** ship everything in one container; SQLite file lives on a mounted volume.
- **No npm build step** preferred — vendor htmx.min.js + CSS as static files to keep selfhosting simple.
