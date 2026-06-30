"""Editing office (clock-in/out) sessions after the fact, from Reports."""
from datetime import date, datetime, timedelta

from app.extensions import db
from app.models import OfficeSession


def _today_at(hour, minute=0):
    return datetime.combine(date.today(), datetime.min.time()).replace(hour=hour, minute=minute)


def _iso(hour, minute=0):
    return _today_at(hour, minute).strftime("%Y-%m-%dT%H:%M")


def test_add_forgotten_session(client, app):
    r = client.post(
        "/reports/office",
        data={"period": "day", "offset": "0",
              "start_at": _iso(9), "end_at": _iso(11, 30), "note": "morning"},
    )
    assert r.status_code == 200
    assert "office-refresh" in r.headers.get("HX-Trigger", "")  # header clock re-totals
    with app.app_context():
        s = OfficeSession.query.one()
        assert s.duration_seconds == int(timedelta(hours=2.5).total_seconds())
        assert s.note == "morning"


def test_add_requires_both_times(client, app):
    client.post("/reports/office", data={"period": "day", "start_at": _iso(9)})  # no end
    with app.app_context():
        assert OfficeSession.query.count() == 0


def test_edit_fixes_times(client, app):
    with app.app_context():
        s = OfficeSession(start_at=_today_at(9), end_at=_today_at(17))
        db.session.add(s)
        db.session.commit()
        sid = s.id

    client.post(f"/reports/office/{sid}",
                data={"period": "day", "start_at": _iso(9), "end_at": _iso(12), "note": "left early"})
    with app.app_context():
        s = db.session.get(OfficeSession, sid)
        assert s.duration_seconds == 3 * 3600
        assert s.note == "left early"


def test_edit_can_close_a_running_session(client, app):
    # Clock in (open session), then set its end time from the report.
    client.post("/office/clock-in")
    with app.app_context():
        sid = OfficeSession.query.one().id

    client.post(f"/reports/office/{sid}",
                data={"period": "day", "start_at": _iso(9), "end_at": _iso(10)})
    with app.app_context():
        s = db.session.get(OfficeSession, sid)
        assert s.end_at is not None and s.duration_seconds == 3600
        assert OfficeSession.query.filter(OfficeSession.end_at.is_(None)).count() == 0


def test_delete_session(client, app):
    with app.app_context():
        s = OfficeSession(start_at=_today_at(9), end_at=_today_at(10))
        db.session.add(s)
        db.session.commit()
        sid = s.id
    r = client.post(f"/reports/office/{sid}/delete", data={"period": "day"})
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(OfficeSession, sid) is None


def test_report_renders_office_session_card(client, app):
    with app.app_context():
        db.session.add(OfficeSession(start_at=_today_at(9), end_at=_today_at(11)))
        db.session.commit()
    html = client.get("/reports/?period=day").get_data(as_text=True)
    assert "Office sessions — clock in/out" in html
    assert "Add a session" in html
