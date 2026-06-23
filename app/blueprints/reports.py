"""Reports & statistics — time summaries, breakdowns, and CSV export."""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date, datetime, timedelta

from flask import Blueprint, Response, render_template, request

from ..models import PomodoroSession, Task, TimeEntry

bp = Blueprint("reports", __name__, url_prefix="/reports")

NO_PROJECT = "No project"
NO_PROJECT_COLOR = "#94a3b8"


def _range_for(period: str) -> tuple[date, date]:
    today = date.today()
    if period == "day":
        return today, today
    if period == "month":
        return today.replace(day=1), today
    # default: week (Mon..today)
    return today - timedelta(days=today.weekday()), today


def _parse_iso(val: str | None) -> date | None:
    if not val:
        return None
    try:
        return date.fromisoformat(val)
    except ValueError:
        return None


def _gather(period: str, custom_from: str | None = None, custom_to: str | None = None) -> dict:
    cf, ct = _parse_iso(custom_from), _parse_iso(custom_to)
    if cf and ct:
        period = "custom"
        start, end = (cf, ct) if cf <= ct else (ct, cf)
    else:
        if period not in {"day", "week", "month"}:
            period = "week"
        start, end = _range_for(period)
    today = date.today()
    start_dt = datetime.combine(start, datetime.min.time())
    end_dt = datetime.combine(end, datetime.max.time())

    entries = (
        TimeEntry.query.filter(TimeEntry.start_at >= start_dt, TimeEntry.start_at <= end_dt)
        .all()
    )

    total = 0
    by_project: dict[str, int] = defaultdict(int)
    by_day_secs: dict[date, int] = defaultdict(int)
    project_color: dict[str, str] = {NO_PROJECT: NO_PROJECT_COLOR}
    for e in entries:
        secs = e.duration_seconds
        total += secs
        task = e.task
        if task and task.project:
            name = task.project.name
            project_color[name] = task.project.color or NO_PROJECT_COLOR
        else:
            name = NO_PROJECT
        by_project[name] += secs
        by_day_secs[e.start_at.date()] += secs

    # A complete day-by-day series (zeros included) for the column chart.
    day_series = []
    cursor = start
    while cursor <= end:
        day_series.append(
            {
                "date": cursor,
                "label": cursor.strftime("%a") if period != "month" else str(cursor.day),
                "secs": by_day_secs.get(cursor, 0),
                "is_today": cursor == today,
            }
        )
        cursor += timedelta(days=1)
    max_day = max((d["secs"] for d in day_series), default=0) or 1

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

    # Estimate vs actual (tasks with an estimate and some activity).
    est_actual = []
    for task in Task.query.filter(Task.estimate_minutes.isnot(None)).all():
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
    tasks_done = Task.query.filter(
        Task.completed_at.isnot(None),
        Task.completed_at >= start_dt,
        Task.completed_at <= end_dt,
    ).count()
    active_days = sum(1 for d in day_series if d["secs"] > 0)
    daily_avg = (total // active_days) if active_days else 0

    # Worklog timeline: entries grouped by day (most recent first), each day's
    # entries in chronological order.
    by_day_entries: dict[date, list] = defaultdict(list)
    for e in entries:
        by_day_entries[e.start_at.date()].append(e)
    worklog = []
    for d in sorted(by_day_entries, reverse=True):
        items = []
        for e in sorted(by_day_entries[d], key=lambda x: x.start_at):
            task = e.task
            project = task.project if (task and task.project) else None
            items.append(
                {
                    "start": e.start_at,
                    "end": e.end_at,
                    "running": e.end_at is None,
                    "secs": e.duration_seconds,
                    "title": task.title if task else "Focus (no task)",
                    "project": project.name if project else None,
                    "color": project.color if project else NO_PROJECT_COLOR,
                    "source": e.source,
                }
            )
        worklog.append({"date": d, "entries": items, "total": sum(i["secs"] for i in items)})

    return {
        "period": period,
        "start": start,
        "end": end,
        "total": total,
        "project_rows": project_rows,
        "donut_css": donut_css,
        "day_series": day_series,
        "max_day": max_day,
        "est_actual": est_actual[:8],
        "pomodoros": pomodoros,
        "pomodoros_started": pomodoros_started,
        "tasks_done": tasks_done,
        "active_days": active_days,
        "daily_avg": daily_avg,
        "worklog": worklog,
        "entries": entries,
    }


@bp.get("/")
def index():
    data = _gather(
        request.args.get("period", "week"),
        request.args.get("from"),
        request.args.get("to"),
    )
    data.pop("entries", None)
    return render_template("reports.html", **data)


@bp.get("/export.csv")
def export_csv():
    period = request.args.get("period", "week")
    data = _gather(period, request.args.get("from"), request.args.get("to"))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["task", "project", "start", "end", "seconds", "source"])
    for e in sorted(data["entries"], key=lambda x: x.start_at):
        task = e.task
        w.writerow(
            [
                task.title if task else "",
                task.project.name if (task and task.project) else "",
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
