"""Days off (holiday / sick / child sick) are excluded from the work quota."""
import io
import json
from datetime import date, datetime, timedelta

from app.extensions import db
from app.models import DayOff, OfficeSession, set_setting


def _last_full_week():
    """Monday..Sunday of last week (fully in the past, so it all counts)."""
    today = date.today()
    monday = today - timedelta(days=today.weekday()) - timedelta(weeks=1)
    return monday, monday + timedelta(days=6)


def _office(day, hours):
    start = datetime.combine(day, datetime.min.time()).replace(hour=8)
    return OfficeSession(start_at=start, end_at=start + timedelta(hours=hours))


def _report(client, start, end):
    return client.get(f"/reports/?from={start}&to={end}").get_data(as_text=True)


def test_add_single_day_off(client, app):
    monday, _ = _last_full_week()
    r = client.post("/reports/days-off",
                    data={"day_from": monday.isoformat(), "kind": "sick", "note": "flu"})
    assert r.status_code == 200
    with app.app_context():
        row = DayOff.query.one()
        assert (row.day, row.kind, row.note) == (monday, "sick", "flu")


def test_span_skips_weekends_and_upserts(client, app):
    monday, sunday = _last_full_week()
    client.post("/reports/days-off", data={"day_from": monday.isoformat(),
                                           "day_to": sunday.isoformat(), "kind": "holiday"})
    with app.app_context():
        assert DayOff.query.count() == 5  # Mon..Fri only
    # Re-marking an existing day updates it rather than duplicating.
    client.post("/reports/days-off", data={"day_from": monday.isoformat(), "kind": "child_sick"})
    with app.app_context():
        assert DayOff.query.count() == 5
        assert DayOff.query.filter_by(day=monday).one().kind == "child_sick"


def test_invalid_kind_falls_back_to_holiday(client, app):
    monday, _ = _last_full_week()
    client.post("/reports/days-off", data={"day_from": monday.isoformat(), "kind": "nope"})
    with app.app_context():
        assert DayOff.query.one().kind == "holiday"


def test_delete_day_off(client, app):
    monday, _ = _last_full_week()
    with app.app_context():
        row = DayOff(day=monday, kind="sick")
        db.session.add(row)
        db.session.commit()
        rid = row.id
    client.post(f"/reports/days-off/{rid}/delete")
    with app.app_context():
        assert DayOff.query.count() == 0


def test_days_off_reduce_quota_and_balance(client, app):
    from app.blueprints.reports import _gather

    monday, sunday = _last_full_week()
    with app.app_context():
        set_setting("daily_work_target_minutes", "480")
        # Worked Mon–Wed 8h, Thursday sick, Friday holiday.
        for i in range(3):
            db.session.add(_office(monday + timedelta(days=i), 8))
        db.session.add(DayOff(day=monday + timedelta(days=3), kind="sick"))
        db.session.add(DayOff(day=monday + timedelta(days=4), kind="holiday"))
        db.session.commit()

        data = _gather("week", monday.isoformat(), sunday.isoformat())
        assert data["quota_days"] == 3
        assert data["quota_total"] == 3 * 8 * 3600
        assert data["quota_balance"] == 0
        assert data["days_off_counts"] == {"holiday": 1, "sick": 1, "child_sick": 0}

        # Without the days off, the same week would be 16h short.
        DayOff.query.delete()
        db.session.commit()
        data = _gather("week", monday.isoformat(), sunday.isoformat())
        assert data["quota_days"] == 5
        assert data["quota_balance"] == -16 * 3600


def test_report_renders_days_off(client, app):
    monday, sunday = _last_full_week()
    with app.app_context():
        db.session.add(DayOff(day=monday, kind="child_sick", note="kita closed"))
        db.session.commit()
    html = _report(client, monday, sunday)
    assert "Child sick" in html
    assert "kita closed" in html
    assert "Work quota" in html


def test_export_import_roundtrip(client, app):
    monday, _ = _last_full_week()
    with app.app_context():
        db.session.add(DayOff(day=monday, kind="sick", note="x"))
        db.session.commit()
    payload = client.get("/export.json").get_data()
    assert json.loads(payload)["days_off"][0]["kind"] == "sick"
    with app.app_context():
        DayOff.query.delete()
        db.session.commit()
    client.post("/import", data={"file": (io.BytesIO(payload), "x.json")},
                content_type="multipart/form-data")
    with app.app_context():
        row = DayOff.query.one()
        assert (row.day, row.kind, row.note) == (monday, "sick", "x")
