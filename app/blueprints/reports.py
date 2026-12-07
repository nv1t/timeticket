"""Reports & statistics — time summaries, breakdowns, and CSV export."""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date, datetime, timedelta

from flask import Blueprint, Response, abort, make_response, render_template, request

from ..extensions import db
from ..localtime import to_local, to_utc_naive
from ..models import (
    DayOff,
    OfficeSession,
    PomodoroSession,
    Project,
    Tag,
    Task,
    TimeEntry,
    get_setting,
)

bp = Blueprint("reports", __name__, url_prefix="/reports")

NO_PROJECT = "No project"
NO_PROJECT_COLOR = "#94a3b8"
NO_TAG = "Untagged"
NO_TAG_COLOR = "#94a3b8"
NO_CATEGORY = "Uncategorized"
NO_CATEGORY_COLOR = "#94a3b8"


def _shift_month(d: date, months: int) -> date:
    """First day of the month ``months`` away from ``d``."""
    m = d.month - 1 + months
    return date(d.year + m // 12, m % 12 + 1, 1)


def _range_for(period: str, offset: int = 0, rolling: bool = False) -> tuple[date, date]:
    """Date range for ``period``, shifted by ``offset`` whole periods
    (0 = current, -1 = previous, +1 = next). When ``rolling`` is set, the week
    and 2-week periods are windows ending today rather than calendar-aligned."""
    today = date.today()
    if period == "day":
        d = today + timedelta(days=offset)
        return d, d
    if period == "month":
        start = _shift_month(today, offset)
        return start, _shift_month(start, 1) - timedelta(days=1)
    if rolling and period in ("week", "2week"):
        # A window ending today (offset 0), stepping back by whole windows.
        span = 14 if period == "2week" else 7
        end = today + timedelta(days=span * offset)
        return end - timedelta(days=span - 1), end
    if period == "2week":
        # Calendar fortnight: last week + this week, shifted by whole fortnights.
        monday = today - timedelta(days=today.weekday())
        start = monday - timedelta(weeks=1) + timedelta(weeks=2 * offset)
        return start, start + timedelta(days=13)
    # default: week (Mon..Sun)
    monday = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
    return monday, monday + timedelta(days=6)


def _parse_iso(val: str | None) -> date | None:
    if not val:
        return None
    try:
        return date.fromisoformat(val)
    except ValueError:
        return None


def _gather(
    period: str,
    custom_from: str | None = None,
    custom_to: str | None = None,
    offset: int = 0,
    project_id: int | None = None,
    tag_id: int | None = None,
) -> dict:
    rolling = get_setting("rolling_periods") == "1"
    cf, ct = _parse_iso(custom_from), _parse_iso(custom_to)
    if cf and ct:
        period = "custom"
        offset = 0
        start, end = (cf, ct) if cf <= ct else (ct, cf)
    else:
        if period not in {"day", "week", "2week", "month"}:
            period = "week"
        start, end = _range_for(period, offset, rolling)
    today = date.today()
    # The range is a span of *local* calendar days; convert its edges to naive
    # UTC so they line up with how start_at/end_at are stored.
    start_dt = to_utc_naive(datetime.combine(start, datetime.min.time()))
    end_dt = to_utc_naive(datetime.combine(end, datetime.max.time()))

    # Optional project/tag filters narrow the whole report ("how much time on
    # what"). Both join Task, so taskless entries drop out when a filter is on.
    q = TimeEntry.query.filter(TimeEntry.start_at >= start_dt, TimeEntry.start_at <= end_dt)
    if project_id or tag_id:
        q = q.join(Task)
        if project_id:
            q = q.filter(Task.project_id == project_id)
        if tag_id:
            q = q.filter(Task.tags.any(Tag.id == tag_id))
    entries = q.all()

    total = 0
    by_project: dict[str, int] = defaultdict(int)
    by_day_secs: dict[date, int] = defaultdict(int)
    project_color: dict[str, str] = {NO_PROJECT: NO_PROJECT_COLOR}
    by_category: dict[str, int] = defaultdict(int)
    category_color: dict[str, str] = {NO_CATEGORY: NO_CATEGORY_COLOR}
    by_tag: dict[str, int] = defaultdict(int)
    tag_color: dict[str, str] = {NO_TAG: NO_TAG_COLOR}
    by_task: dict[int, dict] = {}
    for e in entries:
        secs = e.duration_seconds
        total += secs
        task = e.task
        if task and task.project:
            name = task.project.name
            project_color[name] = task.project.effective_color
            if task.project.category:
                category = task.project.category.name
                category_color[category] = task.project.category.color or NO_CATEGORY_COLOR
            else:
                category = NO_CATEGORY
        else:
            name = NO_PROJECT
            category = NO_CATEGORY
        by_project[name] += secs
        by_category[category] += secs
        by_day_secs[to_local(e.start_at).date()] += secs

        # Time by tag: an entry's seconds count toward each of its task's tags,
        # so multi-tag tasks add to several rows (totals can exceed the grand
        # total — these are "how much time touched this tag", not a partition).
        tags = task.tags if task else []
        if tags:
            for t in tags:
                by_tag[t.name] += secs
                tag_color[t.name] = t.color or NO_TAG_COLOR
        else:
            by_tag[NO_TAG] += secs

        # Time by task — the headline "what did I spend time on" breakdown.
        if task:
            row = by_task.setdefault(
                task.id,
                {
                    "title": task.title,
                    "project": task.project.name if task.project else None,
                    "color": (task.project.effective_color if task.project else NO_PROJECT_COLOR),
                    "secs": 0,
                },
            )
            row["secs"] += secs

    # Days off (holiday / sick / child sick) in range — excluded from the quota.
    days_off = DayOff.query.filter(DayOff.day >= start, DayOff.day <= end).order_by(DayOff.day).all()
    day_off_by_date = {d.day: d for d in days_off}

    # A complete day-by-day series (zeros included) for the column chart.
    day_series = []
    cursor = start
    while cursor <= end:
        day_series.append(
            {
                "date": cursor,
                "label": (
                    str(cursor.day) if period in ("month", "2week") else cursor.strftime("%a")
                ),
                "secs": by_day_secs.get(cursor, 0),
                "is_today": cursor == today,
                "is_weekend": cursor.weekday() >= 5,
                "day_off": day_off_by_date.get(cursor),
            }
        )
        cursor += timedelta(days=1)

    # Project rows + a conic-gradient string for the donut.
    project_rows = []
    for name, secs in sorted(by_project.items(), key=lambda kv: kv[1], reverse=True):
        if secs == 0:
            continue
        project_rows.append(
            {
                "name": name,
                "secs": secs,
                "color": project_color.get(name, NO_PROJECT_COLOR),
                "pct": (secs / total * 100) if total else 0,
            }
        )
    segments, acc = [], 0.0
    for r in project_rows:
        segments.append(f'{r["color"]} {acc:.2f}% {acc + r["pct"]:.2f}%')
        acc += r["pct"]
    donut_css = ", ".join(segments) if segments else "var(--border) 0% 100%"

    # Tag rows (bars, not a donut: tags overlap so they don't partition time).
    tag_rows = []
    for name, secs in sorted(by_tag.items(), key=lambda kv: kv[1], reverse=True):
        if secs == 0:
            continue
        tag_rows.append(
            {
                "name": name,
                "secs": secs,
                "color": tag_color.get(name, NO_TAG_COLOR),
                "pct": (secs / total * 100) if total else 0,
            }
        )

    # Category rows (a partition, like project — every tracked minute has
    # exactly one category or falls into "Uncategorized").
    category_rows = []
    for name, secs in sorted(by_category.items(), key=lambda kv: kv[1], reverse=True):
        if secs == 0:
            continue
        category_rows.append(
            {
                "name": name,
                "secs": secs,
                "color": category_color.get(name, NO_CATEGORY_COLOR),
                "pct": (secs / total * 100) if total else 0,
            }
        )

    # Top tasks by time spent.
    task_rows = sorted(by_task.values(), key=lambda r: r["secs"], reverse=True)
    for r in task_rows:
        r["pct"] = (r["secs"] / total * 100) if total else 0
    top_tasks = task_rows[:10]

    # Estimate vs actual (tasks with an estimate and some activity). Honour the
    # project/tag filter so it stays relevant to the current view.
    est_q = Task.query.filter(Task.estimate_minutes.isnot(None))
    if project_id:
        est_q = est_q.filter(Task.project_id == project_id)
    if tag_id:
        est_q = est_q.filter(Task.tags.any(Tag.id == tag_id))
    est_actual = []
    for task in est_q.all():
        actual = task.tracked_seconds
        if actual == 0 and not task.done:
            continue
        est = task.estimate_minutes * 60
        est_actual.append(
            {
                "title": task.title,
                "estimate": est,
                "actual": actual,
                "pct": (actual / est * 100) if est else 0,
                "over": actual > est,
            }
        )
    est_actual.sort(key=lambda r: r["actual"], reverse=True)

    pomodoros = PomodoroSession.query.filter(
        PomodoroSession.kind == "work",
        PomodoroSession.completed.is_(True),
        PomodoroSession.start_at >= start_dt,
        PomodoroSession.start_at <= end_dt,
    ).count()
    pomodoros_started = PomodoroSession.query.filter(
        PomodoroSession.kind == "work",
        PomodoroSession.start_at >= start_dt,
        PomodoroSession.start_at <= end_dt,
    ).count()
    done_q = Task.query.filter(
        Task.completed_at.isnot(None),
        Task.completed_at >= start_dt,
        Task.completed_at <= end_dt,
    )
    if project_id:
        done_q = done_q.filter(Task.project_id == project_id)
    if tag_id:
        done_q = done_q.filter(Task.tags.any(Tag.id == tag_id))
    tasks_done = done_q.count()
    active_days = sum(1 for d in day_series if d["secs"] > 0)
    daily_avg = (total // active_days) if active_days else 0

    # Office (presence) time vs. tracked task time — how much of the time at
    # work was attributed to tasks. Office sessions are independent of entries.
    office_sessions = OfficeSession.query.filter(
        OfficeSession.start_at >= start_dt, OfficeSession.start_at <= end_dt
    ).all()
    office_secs_by_day: dict[date, int] = defaultdict(int)
    for s in office_sessions:
        office_secs_by_day[to_local(s.start_at).date()] += s.duration_seconds
    office_total = sum(office_secs_by_day.values())
    for d in day_series:
        d["office_secs"] = office_secs_by_day.get(d["date"], 0)
    utilization = (total / office_total * 100) if office_total else 0
    # Configurable daily work target (0 = hidden). Drawn as a goal line on the
    # daily chart; folded into the chart scale below so it's always in view.
    try:
        target_secs = max(int(get_setting("daily_work_target_minutes") or 0), 0) * 60
    except ValueError:
        target_secs = 0
    # Scale the daily chart to whichever series is taller each day (office
    # presence usually dwarfs tracked task time) or the target, so everything fits.
    max_day = (
        max([max(d["secs"], d["office_secs"]) for d in day_series] + [target_secs])
        or 1
    )
    # Work quota: the daily target is expected on every weekday that isn't a
    # day off. ``quota_total`` covers the whole range; the balance only counts
    # days up to today, so a half-finished week isn't shown as a deficit.
    # Office (presence) time is what's measured against it — including any
    # time worked on a weekend or a day off, which simply adds to the balance.
    quota_days = quota_days_to_date = 0
    for d in day_series:
        d["expected"] = d["date"].weekday() < 5 and d["day_off"] is None
        if d["expected"]:
            quota_days += 1
            if d["date"] <= today:
                quota_days_to_date += 1
    quota_total = quota_days * target_secs
    quota_to_date = quota_days_to_date * target_secs
    office_to_date = sum(v for k, v in office_secs_by_day.items() if k <= today)
    quota_balance = office_to_date - quota_to_date
    days_off_counts = {k: 0 for k in DayOff.KINDS}
    for d in days_off:
        days_off_counts[d.kind] = days_off_counts.get(d.kind, 0) + 1

    # Average office presence over active *weekdays*. Saturday/Sunday are
    # ignored as divisor days by default, but any office time tracked on a
    # weekend still counts toward ``office_total`` and so gets spread across the
    # weekdays you were in (mirrors ``daily_avg``, minus the weekend days).
    # Days off are left out of the divisor the same way.
    office_active_days = sum(
        1
        for d, v in office_secs_by_day.items()
        if v > 0 and d.weekday() < 5 and d not in day_off_by_date
    )
    office_daily_avg = (office_total // office_active_days) if office_active_days else 0

    # Editable list of clock-in/out spans (most recent first).
    office_log = [
        {
            "id": s.id,
            "start": s.start_at,
            "end": s.end_at,
            "running": s.end_at is None,
            "secs": s.duration_seconds,
            "note": s.note or "",
        }
        for s in sorted(office_sessions, key=lambda x: x.start_at, reverse=True)
    ]

    # Worklog timeline: entries grouped by day (most recent first), each day's
    # entries in chronological order.
    by_day_entries: dict[date, list] = defaultdict(list)
    for e in entries:
        by_day_entries[to_local(e.start_at).date()].append(e)
    worklog = []
    for d in sorted(by_day_entries, reverse=True):
        items = []
        for e in sorted(by_day_entries[d], key=lambda x: x.start_at):
            task = e.task
            project = task.project if (task and task.project) else None
            items.append(
                {
                    "id": e.id,
                    "note": e.note or "",
                    "start": e.start_at,
                    "end": e.end_at,
                    "running": e.end_at is None,
                    "secs": e.duration_seconds,
                    "title": task.title if task else "Focus (no task)",
                    "project": project.name if project else None,
                    "color": project.effective_color if project else NO_PROJECT_COLOR,
                    "source": e.source,
                }
            )
        worklog.append({"date": d, "entries": items, "total": sum(i["secs"] for i in items)})

    return {
        "period": period,
        "period_label": (
            ("last 7 days" if period == "week" else "last 14 days")
            if rolling and period in ("week", "2week")
            else {"2week": "2 weeks", "custom": "range"}.get(period, period)
        ),
        "offset": offset,
        "can_next": period != "custom" and offset < 0,
        "start": start,
        "end": end,
        "total": total,
        "project_rows": project_rows,
        "donut_css": donut_css,
        "category_rows": category_rows,
        "tag_rows": tag_rows,
        "top_tasks": top_tasks,
        "day_series": day_series,
        "max_day": max_day,
        "est_actual": est_actual[:8],
        "pomodoros": pomodoros,
        "pomodoros_started": pomodoros_started,
        "tasks_done": tasks_done,
        "active_days": active_days,
        "daily_avg": daily_avg,
        "office_total": office_total,
        "office_daily_avg": office_daily_avg,
        "office_active_days": office_active_days,
        "target_secs": target_secs,
        "quota_total": quota_total,
        "quota_days": quota_days,
        "quota_to_date": quota_to_date,
        "quota_balance": quota_balance,
        "days_off": days_off,
        "days_off_counts": days_off_counts,
        "day_off_kinds": DayOff.KINDS,
        "utilization": utilization,
        "office_log": office_log,
        "worklog": worklog,
        "entries": entries,
        # Filter state + options for the filter controls.
        "project_id": project_id,
        "tag_id": tag_id,
        "filtered": bool(project_id or tag_id),
        "all_projects": Project.query.order_by(Project.name).all(),
        "all_tags": Tag.query.order_by(Tag.name).all(),
    }


def _content_data() -> dict:
    """Gather report data for the current view from the request args/form."""
    data = _gather(
        request.values.get("period", "week"),
        request.values.get("from"),
        request.values.get("to"),
        request.values.get("offset", default=0, type=int),
        request.values.get("project_id", type=int),
        request.values.get("tag_id", type=int),
    )
    data.pop("entries", None)
    return data


@bp.get("/")
def index():
    return render_template("reports.html", **_content_data())


def _parse_dt_local(val: str | None):
    if not val:
        return None
    try:
        return to_utc_naive(datetime.fromisoformat(val))
    except ValueError:
        return None


@bp.post("/entries/<int:entry_id>")
def update_entry(entry_id: int):
    """Edit a worklog entry's times/note, then re-render the report view."""
    entry = db.session.get(TimeEntry, entry_id) or abort(404)
    start = _parse_dt_local(request.form.get("start_at"))
    if start is not None:
        entry.start_at = start
    entry.end_at = _parse_dt_local(request.form.get("end_at"))
    entry.note = request.form.get("note", entry.note)
    db.session.commit()
    return render_template("partials/report_content.html", **_content_data())


@bp.post("/entries/<int:entry_id>/delete")
def delete_entry(entry_id: int):
    entry = db.session.get(TimeEntry, entry_id)
    if entry:
        db.session.delete(entry)
        db.session.commit()
    return render_template("partials/report_content.html", **_content_data())


# ----------------------------------------------------- office (clock) sessions

def _office_response():
    """Re-render the report and nudge the header clock to re-total."""
    resp = make_response(render_template("partials/report_content.html", **_content_data()))
    resp.headers["HX-Trigger"] = "office-refresh"
    return resp


@bp.post("/office")
def add_office_session():
    """Add a clock-in/out span you forgot to record (both times required)."""
    start = _parse_dt_local(request.form.get("start_at"))
    end = _parse_dt_local(request.form.get("end_at"))
    if start and end:
        db.session.add(
            OfficeSession(start_at=start, end_at=end, note=request.form.get("note", ""))
        )
        db.session.commit()
    return _office_response()


@bp.post("/office/<int:session_id>")
def update_office_session(session_id: int):
    """Fix a session's clock-in/out times (e.g. a forgotten clock-out)."""
    session = db.session.get(OfficeSession, session_id) or abort(404)
    start = _parse_dt_local(request.form.get("start_at"))
    if start is not None:
        session.start_at = start
    session.end_at = _parse_dt_local(request.form.get("end_at"))  # blank -> still open
    session.note = request.form.get("note", session.note)
    db.session.commit()
    return _office_response()


@bp.post("/office/<int:session_id>/delete")
def delete_office_session(session_id: int):
    session = db.session.get(OfficeSession, session_id)
    if session:
        db.session.delete(session)
        db.session.commit()
    return _office_response()


# ------------------------------------------- days off (holiday / sick days)

@bp.post("/days-off")
def add_day_off():
    """Mark a day (or a from–to span) as a holiday / sick / child-sick day.

    Spans skip weekends, since those aren't counted in the quota anyway. A day
    that is already marked gets its kind and note updated instead."""
    first = _parse_iso(request.form.get("day_from"))
    last = _parse_iso(request.form.get("day_to")) or first
    kind = request.form.get("kind", "holiday")
    if kind not in DayOff.KINDS:
        kind = "holiday"
    note = (request.form.get("note") or "").strip()[:200]
    if first:
        if last < first:
            first, last = last, first
        if (last - first).days > 366:
            abort(400)
        cursor = first
        while cursor <= last:
            if cursor.weekday() < 5 or first == last:
                row = DayOff.query.filter_by(day=cursor).first()
                if row is None:
                    db.session.add(DayOff(day=cursor, kind=kind, note=note))
                else:
                    row.kind, row.note = kind, note
            cursor += timedelta(days=1)
        db.session.commit()
    return render_template("partials/report_content.html", **_content_data())


@bp.post("/days-off/<int:day_off_id>/delete")
def delete_day_off(day_off_id: int):
    row = db.session.get(DayOff, day_off_id)
    if row:
        db.session.delete(row)
        db.session.commit()
    return render_template("partials/report_content.html", **_content_data())


@bp.get("/export.csv")
def export_csv():
    period = request.args.get("period", "week")
    data = _gather(
        period,
        request.args.get("from"),
        request.args.get("to"),
        request.args.get("offset", default=0, type=int),
        request.args.get("project_id", type=int),
        request.args.get("tag_id", type=int),
    )
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["task", "project", "tags", "start", "end", "seconds", "source"])
    for e in sorted(data["entries"], key=lambda x: x.start_at):
        task = e.task
        w.writerow(
            [
                task.title if task else "",
                task.project.name if (task and task.project) else "",
                " ".join(t.name for t in task.tags) if task else "",
                e.start_at.isoformat(timespec="seconds"),
                e.end_at.isoformat(timespec="seconds") if e.end_at else "",
                e.duration_seconds,
                e.source,
            ]
        )
    filename = f"timeticket-{period}-{data['start']}_{data['end']}.csv"
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
