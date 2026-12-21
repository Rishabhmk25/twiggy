"""Opening hours evaluation in Asia/Kolkata (IST) with overnight wraparound support."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from backend.app.config import settings

IST = ZoneInfo("Asia/Kolkata")
_HOURS_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$")


def _to_ist(value: datetime | str) -> datetime:
    """Parse an ISO timestamp string or convert a datetime to IST."""
    if isinstance(value, str):
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    else:
        dt = value
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def get_now(clock_override: datetime | str | None = None) -> datetime:
    """Return the effective current time in IST.

    Precedence:
    1. Explicit ``clock_override`` argument.
    2. ``settings.fixed_clock_iso`` environment configuration.
    3. Current UTC time converted to IST.
    """
    if clock_override is not None:
        return _to_ist(clock_override)
    if settings.fixed_clock_iso:
        return _to_ist(settings.fixed_clock_iso)
    return datetime.now(timezone.utc).astimezone(IST)


def is_within_open_hours(open_hours: str | None, now: datetime | str | None = None) -> bool:
    """Return True if ``now`` (in IST) falls within ``open_hours`` (``HH:MM-HH:MM``).

    Handles both normal windows (e.g. ``"10:00-23:00"``) and overnight
    wraparound windows (e.g. ``"18:00-02:00"``). Missing or unparseable
    hours fail closed (return False).
    """
    if not isinstance(open_hours, str):
        return False
    match = _HOURS_RE.match(open_hours)
    if not match:
        return False

    start_h, start_m, end_h, end_m = (int(g) for g in match.groups())
    if not (0 <= start_h <= 23 and 0 <= start_m <= 59):
        return False
    if not (0 <= end_m <= 59 and (0 <= end_h <= 23 or (end_h == 24 and end_m == 0))):
        return False

    start_min = start_h * 60 + start_m
    end_min = end_h * 60 + end_m

    local_now = get_now(now)
    current_min = local_now.hour * 60 + local_now.minute

    if start_min == end_min:
        return True
    if start_min < end_min:
        return start_min <= current_min < end_min
    # Overnight wraparound (e.g. 18:00-02:00)
    return current_min >= start_min or current_min < end_min


def is_restaurant_open(
    is_open_flag: bool,
    open_hours: str | None,
    now: datetime | str | None = None,
) -> bool:
    """Return True only when ``is_open_flag`` is True and ``now`` is inside ``open_hours``."""
    if is_open_flag is not True:
        return False
    return is_within_open_hours(open_hours, now)
