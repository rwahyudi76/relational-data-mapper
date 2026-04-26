"""Date, time, and timezone transformation suite.

Provides:
- Timezone conversion
- Epoch <-> datetime
- Business days calculation
- Locale-aware parsing (US vs EU date format)
"""

from __future__ import annotations

import contextlib
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo, available_timezones

import structlog

from src.errors import TransformationError

logger = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Timezone conversion
# ---------------------------------------------------------------------------

def convert_timezone(
    value: Any,
    *,
    from_tz: str = "UTC",
    to_tz: str = "UTC",
    **_: Any,
) -> datetime:
    """Convert a datetime from one timezone to another.

    Args:
        value: datetime or parseable string
        from_tz: source timezone name (e.g., "America/New_York", "UTC")
        to_tz: target timezone name
    """
    dt = _ensure_datetime(value)

    try:
        source_tz = ZoneInfo(from_tz)
    except (KeyError, ValueError) as err:
        raise TransformationError(
            f"Unknown source timezone: '{from_tz}'",
            detail={"hint": "Use IANA timezone names, e.g. 'America/New_York'"},
        ) from err

    try:
        target_tz = ZoneInfo(to_tz)
    except (KeyError, ValueError) as err:
        raise TransformationError(
            f"Unknown target timezone: '{to_tz}'",
            detail={"hint": "Use IANA timezone names, e.g. 'Asia/Tokyo'"},
        ) from err

    # If dt is naive, assume it's in the source timezone
    dt = dt.replace(tzinfo=source_tz) if dt.tzinfo is None else dt.astimezone(source_tz)

    return dt.astimezone(target_tz)


def list_timezones(*, filter_prefix: str = "") -> list[str]:
    """Return available IANA timezone names, optionally filtered."""
    zones = sorted(available_timezones())
    if filter_prefix:
        zones = [z for z in zones if z.lower().startswith(filter_prefix.lower())]
    return zones


# ---------------------------------------------------------------------------
# Epoch conversions
# ---------------------------------------------------------------------------

def datetime_to_epoch(value: Any, *, unit: str = "seconds", **_: Any) -> float | int:
    """Convert datetime to epoch timestamp.

    Args:
        unit: "seconds" (default), "milliseconds", or "microseconds"
    """
    dt = _ensure_datetime(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)

    epoch = dt.timestamp()
    if unit == "milliseconds":
        return int(epoch * 1000)
    if unit == "microseconds":
        return int(epoch * 1_000_000)
    return epoch


def epoch_to_datetime(value: Any, *, unit: str = "seconds", tz: str = "UTC", **_: Any) -> datetime:
    """Convert epoch timestamp to datetime.

    Args:
        unit: "seconds", "milliseconds", or "microseconds"
        tz: output timezone
    """
    ts = float(value)
    if unit == "milliseconds":
        ts = ts / 1000
    elif unit == "microseconds":
        ts = ts / 1_000_000

    try:
        target_tz = ZoneInfo(tz)
    except (KeyError, ValueError):
        target_tz = UTC

    return datetime.fromtimestamp(ts, tz=target_tz)


# ---------------------------------------------------------------------------
# Business days
# ---------------------------------------------------------------------------

_DEFAULT_HOLIDAYS: set[date] = set()  # Extend per locale as needed


def add_business_days(
    value: Any,
    *,
    days: int,
    holidays: list[str] | None = None,
    **_: Any,
) -> datetime:
    """Add business days (skipping weekends and optional holidays).

    Args:
        days: number of business days to add (can be negative)
        holidays: list of date strings (YYYY-MM-DD) to skip
    """
    dt = _ensure_datetime(value)
    holiday_set: set[date] = set(_DEFAULT_HOLIDAYS)
    if holidays:
        for h in holidays:
            try:
                holiday_set.add(datetime.strptime(h, "%Y-%m-%d").date())
            except ValueError:
                logger.warning("invalid_holiday_date", value=h)

    direction = 1 if days >= 0 else -1
    remaining = abs(days)
    current = dt

    while remaining > 0:
        current += timedelta(days=direction)
        d = current.date() if isinstance(current, datetime) else current
        # Skip weekends (5=Saturday, 6=Sunday)
        if d.weekday() in (5, 6):
            continue
        if d in holiday_set:
            continue
        remaining -= 1

    return current


def count_business_days(
    start: Any,
    end: Any,
    *,
    holidays: list[str] | None = None,
    **_: Any,
) -> int:
    """Count business days between two dates (exclusive of end)."""
    start_dt = _ensure_datetime(start)
    end_dt = _ensure_datetime(end)

    holiday_set: set[date] = set(_DEFAULT_HOLIDAYS)
    if holidays:
        for h in holidays:
            with contextlib.suppress(ValueError):
                holiday_set.add(datetime.strptime(h, "%Y-%m-%d").date())

    count = 0
    current = start_dt
    direction = 1 if end_dt >= start_dt else -1

    while (direction == 1 and current < end_dt) or (direction == -1 and current > end_dt):
        d = current.date() if isinstance(current, datetime) else current
        if d.weekday() not in (5, 6) and d not in holiday_set:
            count += 1
        current += timedelta(days=direction)

    return count


# ---------------------------------------------------------------------------
# Locale-aware parsing
# ---------------------------------------------------------------------------

class DateLocale(StrEnum):
    US = "us"      # MM/DD/YYYY
    EU = "eu"      # DD/MM/YYYY
    ISO = "iso"    # YYYY-MM-DD
    UK = "uk"      # DD/MM/YYYY (alias for EU)
    JP = "jp"      # YYYY/MM/DD


_LOCALE_FORMATS: dict[DateLocale, list[str]] = {
    DateLocale.US: [
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %I:%M %p",
        "%m/%d/%Y",
        "%m-%d-%Y",
        "%m.%d.%Y",
    ],
    DateLocale.EU: [
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d.%m.%Y",
    ],
    DateLocale.UK: [
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y",
        "%d-%m-%Y",
    ],
    DateLocale.ISO: [
        "%Y-%m-%dT%H:%M:%S.%f%z",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
    ],
    DateLocale.JP: [
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d",
        "%Y年%m月%d日",
    ],
}


def parse_date_locale(
    value: Any,
    *,
    locale: str = "iso",
    **_: Any,
) -> datetime:
    """Parse a date string using locale-specific format rules."""
    s = str(value).strip()
    try:
        loc = DateLocale(locale.lower())
    except ValueError as err:
        raise TransformationError(
            f"Unknown date locale: '{locale}'",
            detail={"available": [loc_item.value for loc_item in DateLocale]},
        ) from err

    formats = _LOCALE_FORMATS.get(loc, [])
    for fmt in formats:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue

    # Fallback: try ISO as last resort
    if loc != DateLocale.ISO:
        for fmt in _LOCALE_FORMATS[DateLocale.ISO]:
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                continue

    raise TransformationError(
        f"Cannot parse date '{s}' with locale '{locale}'",
        detail={"locale": locale, "value": s},
    )


def format_date_locale(
    value: Any,
    *,
    locale: str = "iso",
    include_time: bool = False,
    **_: Any,
) -> str:
    """Format a datetime using locale-specific conventions."""
    dt = _ensure_datetime(value)
    formats = {
        "us": "%m/%d/%Y" + (" %I:%M %p" if include_time else ""),
        "eu": "%d/%m/%Y" + (" %H:%M:%S" if include_time else ""),
        "uk": "%d/%m/%Y" + (" %H:%M:%S" if include_time else ""),
        "iso": "%Y-%m-%d" + ("T%H:%M:%S" if include_time else ""),
        "jp": "%Y/%m/%d" + (" %H:%M:%S" if include_time else ""),
    }
    fmt = formats.get(locale.lower())
    if fmt is None:
        raise TransformationError(f"Unknown date locale: '{locale}'")
    return dt.strftime(fmt)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ensure_datetime(value: Any) -> datetime:
    """Convert a value to datetime, auto-detecting format."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, date) and not isinstance(value, datetime):
        return datetime(value.year, value.month, value.day)

    from src.services.transformations.functions import _parse_date
    return _parse_date(value)
