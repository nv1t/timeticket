"""Import calendar events (e.g. an O365/Outlook "Publish a calendar" .ics
feed, or a plain exported .ics file) into normalized event records.

Recurring events (RRULE) are expanded into individual occurrences within a
bounded window — a live subscription can define a rule that repeats forever,
and we only ever want the occurrences near "now" as actual scheduled tasks.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from dateutil.rrule import rrulestr
from icalendar import Calendar

from .localtime import to_local

# Recurring events expand to at most this many occurrences, so a bad/huge
# RRULE (e.g. "every 5 minutes, forever") can't blow up an import.
MAX_OCCURRENCES_PER_EVENT = 200


@dataclass
class ImportedEvent:
    uid: str  # unique per occurrence — safe to dedupe/re-sync on
    title: str
    start_date: date
    start_time: object | None  # datetime.time, or None for an all-day event
    estimate_minutes: int | None


def _as_local(value) -> tuple[date, object | None]:
    """A DTSTART/occurrence value (date or datetime, naive or aware) -> a
    (date, time-or-None) pair in the app's display timezone."""
    if isinstance(value, datetime):
        local = to_local(value) if value.tzinfo else value
        return local.date(), local.time().replace(microsecond=0)
    return value, None  # a bare `date` -> an all-day event, no time


def _duration_minutes(dtstart, dtend) -> int | None:
    # All-day events (plain `date`, no time-of-day) don't get an estimate —
    # a 1-day span isn't a meaningful work-session time budget.
    if dtend is None or not isinstance(dtstart, datetime) or not isinstance(dtend, datetime):
        return None
    delta = dtend - dtstart
    minutes = round(delta.total_seconds() / 60)
    return minutes if minutes > 0 else None


def parse_ics(data: bytes, window_start: date, window_end: date) -> list[ImportedEvent]:
    """Parse raw .ics bytes into a flat list of importable events.

    Non-recurring events are always included regardless of ``window_*``
    (the feed/file itself is the filter); recurring events are expanded only
    within [window_start, window_end].
    """
    cal = Calendar.from_ical(data)
    events: list[ImportedEvent] = []

    for component in cal.walk("VEVENT"):
        base_uid = str(component.get("uid") or "")
        summary = str(component.get("summary") or "Untitled event").strip()
        dtstart_prop = component.get("dtstart")
        if not base_uid or dtstart_prop is None:
            continue  # can't dedupe / can't schedule without these
        dtstart = dtstart_prop.dt
        dtend_prop = component.get("dtend")
        dtend = dtend_prop.dt if dtend_prop is not None else None
        estimate = _duration_minutes(dtstart, dtend)

        rrule_prop = component.get("rrule")
        if not rrule_prop:
            start_date, start_time = _as_local(dtstart)
            events.append(ImportedEvent(base_uid, summary, start_date, start_time, estimate))
            continue

        exdates = set()
        for exdate_prop in component.get("exdate", []) or []:
            items = exdate_prop.dts if hasattr(exdate_prop, "dts") else [exdate_prop]
            for item in items:
                exdates.add(item.dt)

        is_aware = isinstance(dtstart, datetime) and dtstart.tzinfo is not None
        naive_dtstart = dtstart.replace(tzinfo=None) if is_aware else dtstart
        exdates_naive = {
            d.replace(tzinfo=None) if isinstance(d, datetime) and d.tzinfo else d
            for d in exdates
        }

        window_from = datetime.combine(window_start, datetime.min.time())
        window_to = datetime.combine(window_end, datetime.max.time())
        try:
            rule = rrulestr(rrule_prop.to_ical().decode(), dtstart=naive_dtstart)
            occurrences = rule.between(window_from, window_to, inc=True)
        except (ValueError, TypeError):
            occurrences = []

        for occ in occurrences[:MAX_OCCURRENCES_PER_EVENT]:
            if occ in exdates_naive:
                continue
            occ_start = occ.replace(tzinfo=dtstart.tzinfo) if is_aware else occ
            start_date, start_time = _as_local(occ_start)
            uid = f"{base_uid}:{occ.isoformat()}"
            events.append(ImportedEvent(uid, summary, start_date, start_time, estimate))

    return events


def default_window(today: date | None = None) -> tuple[date, date]:
    """A sensible default expansion window: recent past through next ~6 months."""
    today = today or date.today()
    return today - timedelta(days=30), today + timedelta(days=182)
