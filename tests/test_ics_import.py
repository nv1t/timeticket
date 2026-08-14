"""ICS (O365/Outlook) calendar import: parsing and the import endpoint."""
import io
from datetime import date

from app.ics_import import parse_ics
from app.models import Task

WINDOW = (date(2026, 1, 1), date(2026, 12, 31))


def _ics(*vevents: str) -> bytes:
    body = "\n".join(vevents)
    return (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//Test//EN\r\n"
        f"{body}\r\n"
        "END:VCALENDAR\r\n"
    ).encode()


def _dt_line(name: str, value: str) -> str:
    """`value` is either a timed stamp ("20260820T090000Z") or a bare date
    ("20260821") for an all-day event."""
    if "T" in value:
        return f"{name}:{value}"
    return f"{name};VALUE=DATE:{value}"


def _vevent(uid, dtstart, dtend=None, summary="Event", rrule=None):
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        "DTSTAMP:20260101T000000Z",
        _dt_line("DTSTART", dtstart),
        f"SUMMARY:{summary}",
    ]
    if dtend:
        lines.append(_dt_line("DTEND", dtend))
    if rrule:
        lines.append(f"RRULE:{rrule}")
    lines.append("END:VEVENT")
    return "\r\n".join(lines)


def _upload(data: bytes):
    return {"file": (io.BytesIO(data), "cal.ics")}


# ------------------------------------------------------------- parse_ics

def test_parse_single_timed_event():
    data = _ics(_vevent("abc-1", "20260820T090000Z", "20260820T093000Z", "Standup"))
    events = parse_ics(data, *WINDOW)
    assert len(events) == 1
    ev = events[0]
    assert ev.uid == "abc-1"
    assert ev.title == "Standup"
    assert ev.start_date == date(2026, 8, 20)
    assert ev.start_time.strftime("%H:%M") == "09:00"
    assert ev.estimate_minutes == 30


def test_parse_all_day_event_has_no_time_or_estimate():
    data = _ics(_vevent("abc-2", "20260821", "20260822", "Company holiday"))
    events = parse_ics(data, *WINDOW)
    assert len(events) == 1
    ev = events[0]
    assert ev.start_date == date(2026, 8, 21)
    assert ev.start_time is None
    assert ev.estimate_minutes is None


def test_parse_event_without_uid_or_dtstart_is_skipped():
    data = _ics("BEGIN:VEVENT\r\nSUMMARY:No uid\r\nDTSTART:20260820T090000Z\r\nEND:VEVENT")
    assert parse_ics(data, *WINDOW) == []


def test_parse_recurring_event_expands_within_window():
    # Weekly on Monday, starting 2026-08-17, 4 occurrences.
    data = _ics(_vevent(
        "weekly-1", "20260817T090000Z", "20260817T093000Z", "Weekly Sync",
        rrule="FREQ=WEEKLY;COUNT=4",
    ))
    events = parse_ics(data, date(2026, 8, 1), date(2026, 9, 30))
    assert len(events) == 4
    dates = sorted(e.start_date for e in events)
    assert dates == [date(2026, 8, 17), date(2026, 8, 24), date(2026, 8, 31), date(2026, 9, 7)]
    # Each occurrence gets its own uid so re-syncing updates rather than duplicates.
    assert len({e.uid for e in events}) == 4
    assert all(e.estimate_minutes == 30 for e in events)


def test_parse_recurring_event_respects_window_bounds():
    data = _ics(_vevent("weekly-2", "20260101T090000Z", rrule="FREQ=WEEKLY;COUNT=52"))
    events = parse_ics(data, date(2026, 6, 1), date(2026, 6, 30))
    assert events  # some occurrences fall inside June
    assert all(date(2026, 6, 1) <= e.start_date <= date(2026, 6, 30) for e in events)


# ------------------------------------------------------------ endpoint

def test_import_ics_file_creates_meeting_tasks(client, app):
    data = _ics(_vevent("file-1", "20260820T140000Z", "20260820T150000Z", "Client Call"))
    r = client.post("/import-ics", data=_upload(data), content_type="multipart/form-data")
    assert r.status_code in (302, 200)
    with app.app_context():
        t = Task.query.filter_by(external_uid="file-1").first()
        assert t is not None
        assert t.title == "Client Call"
        assert t.kind == "meeting"
        assert t.scheduled_date == date(2026, 8, 20)
        assert t.estimate_minutes == 60


def test_import_ics_reimport_updates_instead_of_duplicating(client, app):
    data = _ics(_vevent("file-2", "20260820T140000Z", "20260820T150000Z", "Client Call"))
    for _ in range(2):
        client.post("/import-ics", data=_upload(data), content_type="multipart/form-data")
    with app.app_context():
        matches = Task.query.filter_by(external_uid="file-2").all()
        assert len(matches) == 1


def test_import_ics_reimport_with_moved_time_updates_schedule(client, app):
    first = _ics(_vevent("file-3", "20260820T140000Z", "20260820T150000Z", "Client Call"))
    client.post("/import-ics", data=_upload(first), content_type="multipart/form-data")
    moved = _ics(_vevent("file-3", "20260821T100000Z", "20260821T110000Z", "Client Call"))
    client.post("/import-ics", data=_upload(moved), content_type="multipart/form-data")
    with app.app_context():
        t = Task.query.filter_by(external_uid="file-3").first()
        assert t.scheduled_date == date(2026, 8, 21)
        assert t.scheduled_time.strftime("%H:%M") == "10:00"


def test_import_ics_rejects_non_http_url(client, app):
    r = client.post("/import-ics", data={"url": "file:///etc/passwd"})
    assert r.status_code in (302, 200)
    with app.app_context():
        assert Task.query.count() == 0


def test_import_ics_requires_file_or_url(client, app):
    r = client.post("/import-ics", data={})
    assert r.status_code in (302, 200)
    with app.app_context():
        assert Task.query.count() == 0
