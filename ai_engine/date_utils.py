"""Spoken date/time parsing helpers (pure Python, no Django)."""
import re
from datetime import date, datetime, time, timedelta

WD = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
MON = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8,
       "september": 9, "october": 10, "november": 11, "december": 12}
NUMW = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
        "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "thirty": 30}
_N = r"(\d+|" + "|".join(NUMW) + ")"
_WD = "|".join(WD)
_MON = "|".join(MON)
_PRE = r"(?:(?:on|for|by|before|until)\s+)?"

REL_TIME = re.compile(rf"\bin\s+{_N}\s+(minutes?|mins?|hours?|hrs?)\b", re.I)
REL_DAY = re.compile(rf"\bin\s+{_N}\s+(days?|weeks?)\b", re.I)
AMPM = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s?m\b\.?", re.I)
CLOCK = re.compile(r"\b(?:at\s+)?(\d{1,2}):(\d{2})\b")
AT_HOUR = re.compile(r"\bat\s+(\d{1,2})(?:\s*o'?clock)?\b(?![:\d])", re.I)

_STRIP = [re.compile(p, re.I) for p in [
    rf"\bin\s+{_N}\s+(?:minutes?|mins?|hours?|hrs?|days?|weeks?)\b",
    rf"\b{_PRE}day after tomorrow\b",
    rf"\b{_PRE}tomorrow(?:\s+(?:morning|afternoon|evening|night))?\b",
    rf"\b{_PRE}(?:today|tonight|this (?:morning|afternoon|evening))\b",
    rf"\b{_PRE}next week\b",
    rf"\b{_PRE}(?:(?:next|this|coming)\s+)?(?:{_WD})\b",
    rf"\b{_PRE}(?:the\s+)?\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MON})\b",
    rf"\b{_PRE}(?:{_MON})\s+\d{{1,2}}(?:st|nd|rd|th)?\b",
    rf"\b{_PRE}\d{{4}}-\d{{1,2}}-\d{{1,2}}\b",
    r"\b(?:at\s+|by\s+|around\s+)?\d{1,2}(?::\d{2})?\s*[ap]\.?\s?m\b\.?",
    r"\b(?:at\s+|by\s+)?(?:noon|midnight)\b",
    r"\b(?:at\s+)\d{1,2}(?::\d{2})?(?:\s*o'?clock)?\b(?![:\d])",
]]


def _num(s):
    return int(s) if s.isdigit() else NUMW[s.lower()]


def parse_time(text):
    m = AMPM.search(text)
    if m:
        h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3).lower()
        if not (1 <= h <= 12) or mi > 59:
            return None
        return time((h % 12) + (12 if ap == "p" else 0), mi)
    if re.search(r"\bnoon\b", text, re.I):
        return time(12, 0)
    if re.search(r"\bmidnight\b", text, re.I):
        return time(0, 0)
    m = CLOCK.search(text)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        if h < 24 and mi < 60:
            return time(h + 12 if 1 <= h <= 7 else h, mi)  # office hours: "3:30" means 3:30 PM
    m = AT_HOUR.search(text)
    if m and 1 <= int(m.group(1)) <= 12:
        h = int(m.group(1))
        return time(h + 12 if 1 <= h <= 7 else h, 0)
    return None


def parse_date(text, now):
    t, today = text.lower(), now.date()
    if "day after tomorrow" in t:
        return today + timedelta(days=2)
    if re.search(r"\btomorrow\b", t):
        return today + timedelta(days=1)
    if re.search(r"\b(today|tonight|this (morning|afternoon|evening))\b", t):
        return today
    m = REL_DAY.search(t)
    if m:
        n = _num(m.group(1))
        return today + timedelta(days=n * (7 if m.group(2).startswith("w") else 1))
    if re.search(r"\bnext week\b", t):
        return today + timedelta(days=7)
    m = re.search(rf"\b({_WD})\b", t)
    if m:
        delta = (WD[m.group(1)] - today.weekday()) % 7
        return today + timedelta(days=delta or 7)
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", t)
    candidates = []
    if m:
        candidates.append((int(m.group(1)), int(m.group(2)), int(m.group(3))))
    else:
        m1 = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MON})\b", t)
        m2 = re.search(rf"\b({_MON})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", t)
        if m1:
            candidates.append((None, MON[m1.group(2)], int(m1.group(1))))
        elif m2:
            candidates.append((None, MON[m2.group(1)], int(m2.group(2))))
    for y, mo, d in candidates:
        try:
            if y:
                return date(y, mo, d)
            res = date(today.year, mo, d)
            return res if res >= today else date(today.year + 1, mo, d)
        except ValueError:
            return None
    return None


def resolve_when(text, now, default_time=None):
    """-> (aware datetime | None, time_was_spoken)."""
    m = REL_TIME.search(text)
    if m:
        n = _num(m.group(1))
        delta = timedelta(hours=n) if m.group(2).lower().startswith("h") else timedelta(minutes=n)
        return (now + delta).replace(second=0, microsecond=0), True
    d, tm = parse_date(text, now), parse_time(text)
    if d is None and tm is None:
        return None, False
    if d is None:
        dt = datetime.combine(now.date(), tm, tzinfo=now.tzinfo)
        return (dt + timedelta(days=1) if dt <= now else dt), True
    return datetime.combine(d, tm or default_time or time(9, 0), tzinfo=now.tzinfo), tm is not None


def to_param(dt, known):
    return dt.strftime("%Y-%m-%dT%H:%M") if known else dt.date().isoformat()


def parse_param(value, tzinfo, default_time=None):
    """Parse 'YYYY-MM-DDTHH:MM' or 'YYYY-MM-DD' -> (aware datetime | None, time_known)."""
    value = (value or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=tzinfo), True
        except ValueError:
            pass
    try:
        d = date.fromisoformat(value[:10])
        return datetime.combine(d, default_time or time(9, 0), tzinfo=tzinfo), False
    except ValueError:
        return None, False


def strip_when(text):
    """Remove date/time phrases so what is left can be used as a title."""
    out = text
    for p in _STRIP:
        out = p.sub(" ", out)
    out = re.sub(r"\s+", " ", out).strip(" .,;:!?-")
    out = re.sub(r"\b(?:on|at|by|for|before|until|due|in)$", "", out, flags=re.I).strip(" .,;:!?-")
    return re.sub(r"^(?:to|about|that|for|of|on|at|by|due)\s+", "", out, flags=re.I)


def day_bounds(now):
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)
