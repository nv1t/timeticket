"""Office clock — global clock-in/clock-out for true presence time.

Independent of task timers and Pomodoro: clocking in/out never starts or stops
them, and they never stop the office clock. As a convenience, starting any task
timer or Pomodoro *auto-clocks-you-in* (via :func:`ensure_clocked_in`) so you
never lose presence time by forgetting — but clocking out is always manual.
"""
from __future__ import annotations

from datetime import UTC, date, datetime

from flask import Blueprint, jsonify, make_response, render_template

from ..extensions import db
from ..localtime import to_local, to_utc_naive
from ..models import OfficeSession, utcnow

bp = Blueprint("office", __name__, url_prefix="/office")


def open_session() -> OfficeSession | None:
    """The currently clocked-in session, if any."""
    return OfficeSession.query.filter(OfficeSession.end_at.is_(None)).first()


def ensure_clocked_in() -> OfficeSession:
    """Clock in if not already. Does not commit (callers do), mirroring
    ``ensure_work_session`` so it can be folded into another request's work."""
    session = open_session()
    if session is None:
        session = OfficeSession()
        db.session.add(session)
    return session


def _sessions_on(day: date) -> list[OfficeSession]:
    # ``day`` is a local calendar day; translate its edges to naive UTC to
    # match how start_at is stored.
    start = to_utc_naive(datetime.combine(day, datetime.min.time()))
    end = to_utc_naive(datetime.combine(day, datetime.max.time()))
    return OfficeSession.query.filter(
        OfficeSession.start_at >= start, OfficeSession.start_at <= end
    ).all()


def office_seconds_on(day: date) -> int:
    """Total office time for all sessions that started on ``day`` (a running
    session counts up to now). Sums across multiple clock-in/out cycles."""
    return sum(s.duration_seconds for s in _sessions_on(day))


def clock_context() -> dict:
    """State for the header clock widget. ``closed_secs`` is the finished time
    so far today; the JS ticks the live session on top of that, so the widget
    always shows today's *running total* across every clock-in/out cycle."""
    clock = open_session()
    closed_secs = sum(
        s.duration_seconds
        for s in _sessions_on(to_local(utcnow()).date())
        if s.end_at is not None
    )
    return {
        "clock": clock,
        "closed_secs": closed_secs,
        "today_secs": closed_secs + (clock.duration_seconds if clock else 0),
    }


def _render_clock():
    # The header context processor injects ``office_clock`` for any template.
    return render_template("partials/office_clock.html")


def _clock_response():
    """The clock widget plus a nudge for the today-summary to re-total."""
    resp = make_response(_render_clock())
    resp.headers["HX-Trigger"] = "tasks-changed"
    return resp


@bp.get("/")
def panel():
    """Re-render just the clock widget (event-driven refresh)."""
    return _render_clock()


@bp.post("/clock-in")
def clock_in():
    ensure_clocked_in()
    db.session.commit()
    return _clock_response()


@bp.post("/clock-out")
def clock_out():
    session = open_session()
    if session:
        session.end_at = utcnow()
        db.session.commit()
    return _clock_response()


@bp.get("/status")
def status():
    """Live state for the header clock (server-authoritative start time)."""
    session = open_session()
    if not session:
        return jsonify(running=False)
    start = session.start_at
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    return jsonify(
        running=True,
        start_at=start.isoformat(),
        elapsed_seconds=session.duration_seconds,
    )
