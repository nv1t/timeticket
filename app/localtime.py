"""Timezone helpers for the display/input boundary.

Everything in the database is stored as *naive UTC* (see ``models.utcnow``).
Humans, however, think in their local wall-clock time, so timestamps must be
converted to local time on the way out (display) and back to UTC on the way in
(form parsing). The display timezone is the ``TIMEZONE`` (or ``TZ``) env var if
set, otherwise the server's own local timezone.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def display_tz():
    """The timezone to show times in — configured, or the server's local one."""
    name = os.environ.get("TIMEZONE") or os.environ.get("TZ")
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    # datetime.now().astimezone() attaches the server's local tzinfo.
    return datetime.now().astimezone().tzinfo


def to_local(dt: datetime | None) -> datetime | None:
    """Naive-UTC (or aware) datetime -> aware datetime in the display tz."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(display_tz())


def to_utc_naive(dt: datetime | None) -> datetime | None:
    """Datetime entered in local time -> naive UTC, matching how we store it.

    A naive input is assumed to be in the display tz (that's what a browser's
    ``datetime-local`` field gives us); an aware input is respected as-is.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=display_tz())
    return dt.astimezone(timezone.utc).replace(tzinfo=None)
