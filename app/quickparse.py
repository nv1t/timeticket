"""Todoist-style quick-add parser.

Turns a single line of text into structured task fields. Supported syntax:

    Buy milk #Groceries @errand p1 tomorrow ~30m

    #project        assign a project (create if new); use #"Two words" for spaces
    @tag            add a tag (repeatable);          use @"Two words" for spaces
    p1 p2 p3 p4     priority — p1 = highest (maps to High), p4 = none
    ~30m ~1h ~1h30m ~90   time estimate (the trailing bare number = minutes)
    <date>          natural due date, no sigil (Todoist-style), e.g.:
                    today, tonight, tomorrow, tmr, mon..sun / monday..sunday,
                    "next week", "next month", "in 3 days", "in 2 weeks",
                    2026-07-01, "jul 1", "1 jul"

Everything left over after the tokens are removed becomes the title.
The parser only *suggests* values; the caller decides whether explicit form
fields take precedence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

# priority token (p1..p4) -> internal 0..3 scale (3 = High)
_PRIORITY_MAP = {"p1": 3, "p2": 2, "p3": 1, "p4": 0}

_WEEKDAYS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2, "thursday": 3, "thu": 3, "thurs": 3,
    "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6,
}
_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


@dataclass
class ParsedQuickAdd:
    title: str = ""
    project: str | None = None
    tags: list[str] = field(default_factory=list)
    priority: int | None = None
    estimate_minutes: int | None = None
    due_date: date | None = None
    recurrence: str = ""


def _extract_recurrence(text: str) -> tuple[str, str]:
    """Pull a recurrence phrase, return (text_without_it, recurrence).

    'every day'/'daily' -> daily, 'every week'/'weekly' -> weekly,
    'every month'/'monthly' -> monthly. 'every monday' -> weekly (the weekday
    is left in the text so the date parser schedules the first occurrence).
    """
    patterns = [
        (r"\bevery\s+day\b|\bdaily\b", "daily", True),
        (r"\bevery\s+week\b|\bweekly\b", "weekly", True),
        (r"\bevery\s+month\b|\bmonthly\b", "monthly", True),
        (r"\bevery\s+(?=(?:mon|tue|wed|thu|fri|sat|sun))", "weekly", False),
    ]
    for pattern, rec, strip_all in patterns:
        m = re.search(pattern, text, flags=re.IGNORECASE)
        if not m:
            continue
        if strip_all:
            text = (text[: m.start()] + " " + text[m.end():]).strip()
        else:  # drop just the word "every", keep the weekday for date parsing
            text = (text[: m.start()] + " " + text[m.end():]).strip()
        return re.sub(r"\s{2,}", " ", text).strip(), rec
    return text, ""


def _next_weekday(today: date, target: int) -> date:
    """Next occurrence of weekday `target` (0=Mon). Today's weekday -> +7."""
    delta = (target - today.weekday()) % 7
    return today + timedelta(days=delta or 7)


def _parse_estimate(token: str) -> int | None:
    """`~1h30m`, `~2h`, `~45m`, `~90` (bare = minutes) -> total minutes."""
    body = token[1:].lower()
    if not body:
        return None
    if body.isdigit():
        return int(body)
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?", body)
    if not m or not (m.group(1) or m.group(2)):
        return None
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def _extract_dates(text: str, today: date) -> tuple[str, date | None]:
    """Find one due-date phrase, return (text_without_it, date)."""
    due: date | None = None

    # Ordered (longest / most specific first) regex patterns. Each handler
    # receives the match and returns a date or None.
    def relative(m):
        n = int(m.group(1))
        unit = m.group(2).lower()
        return today + timedelta(weeks=n) if unit.startswith("week") else today + timedelta(days=n)

    patterns: list[tuple[str, callable]] = [
        (r"\bin (\d+) (days?|weeks?)\b", relative),
        (r"\bnext week\b", lambda m: today + timedelta(days=7 - today.weekday())),
        (r"\bnext month\b", lambda m: (today.replace(day=1) + timedelta(days=32)).replace(day=1)),
        (r"\b(today|tonight)\b", lambda m: today),
        (r"\b(tomorrow|tmr)\b", lambda m: today + timedelta(days=1)),
        (r"\b(\d{4})-(\d{2})-(\d{2})\b",
         lambda m: date(int(m.group(1)), int(m.group(2)), int(m.group(3)))),
        (r"\b([a-z]{3,9}) (\d{1,2})\b", _month_day),   # jul 1
        (r"\b(\d{1,2}) ([a-z]{3,9})\b", _day_month),    # 1 jul
        (r"\b(" + "|".join(sorted(_WEEKDAYS, key=len, reverse=True)) + r")\b",
         lambda m: _next_weekday(today, _WEEKDAYS[m.group(1).lower()])),
    ]

    for pattern, handler in patterns:
        m = re.search(pattern, text, flags=re.IGNORECASE)
        if not m:
            continue
        try:
            parsed = handler(m)
        except (ValueError, KeyError):
            continue
        if parsed is None:
            continue
        due = parsed
        text = (text[: m.start()] + " " + text[m.end():]).strip()
        break

    return text, due


def _month_day(m):
    mon = _MONTHS.get(m.group(1).lower())
    if not mon:
        return None
    return _resolve_md(mon, int(m.group(2)))


def _day_month(m):
    mon = _MONTHS.get(m.group(2).lower())
    if not mon:
        return None
    return _resolve_md(mon, int(m.group(1)))


def _resolve_md(month: int, day: int, today: date | None = None) -> date | None:
    today = today or date.today()
    try:
        d = date(today.year, month, day)
    except ValueError:
        return None
    # If the date already passed this year, assume next year.
    return d.replace(year=today.year + 1) if d < today else d


def parse_quick_add(text: str, today: date | None = None) -> ParsedQuickAdd:
    today = today or date.today()
    result = ParsedQuickAdd()

    # 1. Pull quoted #"projects" / @"tags" first so spaces are preserved.
    def take_quoted(sigil: str, store):
        def repl(m):
            store(m.group(1).strip())
            return " "
        return re.sub(sigil + r'"([^"]+)"', repl, text)

    text = take_quoted("#", lambda v: setattr(result, "project", v))
    text = take_quoted("@", result.tags.append)

    # 2. Recurrence ("every week", "daily", "every monday"), then the date.
    text, result.recurrence = _extract_recurrence(text)
    text, result.due_date = _extract_dates(text, today)

    # 3. Token pass for the sigil/short tokens.
    title_parts: list[str] = []
    for tok in text.split():
        low = tok.lower()
        if tok.startswith("#") and len(tok) > 1:
            result.project = tok[1:]
        elif tok.startswith("@") and len(tok) > 1:
            result.tags.append(tok[1:])
        elif low in _PRIORITY_MAP:
            result.priority = _PRIORITY_MAP[low]
        elif tok.startswith("~") and len(tok) > 1:
            est = _parse_estimate(tok)
            if est is not None:
                result.estimate_minutes = est
            else:
                title_parts.append(tok)
        else:
            title_parts.append(tok)

    result.title = re.sub(r"\s{2,}", " ", " ".join(title_parts)).strip()
    # de-dupe tags preserving order
    seen: set[str] = set()
    result.tags = [t for t in result.tags if not (t.lower() in seen or seen.add(t.lower()))]
    return result
