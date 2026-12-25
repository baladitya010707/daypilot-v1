"""Timezone and RFC 3339 UTC timestamp utilities."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def utc_now() -> datetime:
    """Return current timezone-aware UTC instant."""
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime) -> datetime:
    """Convert an aware datetime to UTC; reject naive datetimes."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Timestamp must include an explicit timezone offset (e.g. 'Z' or '+05:30').")
    return dt.astimezone(timezone.utc)


def format_utc_rfc3339(dt: datetime) -> str:
    """Serialize a timezone-aware datetime as RFC 3339 UTC ending in 'Z'."""
    utc_dt = ensure_utc(dt)
    # Strip sub-second noise only if zero, else preserve millisecond precision cleanly
    if utc_dt.microsecond == 0:
        return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return utc_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_rfc3339(value: str | datetime) -> datetime:
    """Parse an RFC 3339 string or datetime requiring an explicit offset."""
    if isinstance(value, datetime):
        return ensure_utc(value)
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    elif text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("Invalid RFC 3339 timestamp format.") from exc
    return ensure_utc(dt)


def validate_iana_timezone(tz_name: str) -> str:
    """Validate and return an IANA timezone name."""
    cleaned = tz_name.strip()
    if not cleaned:
        raise ValueError("Timezone is required.")
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(f"Unknown IANA timezone: '{cleaned}'.") from exc
    return cleaned


def get_zoneinfo(tz_name: str) -> ZoneInfo:
    """Return ZoneInfo for a validated IANA timezone name."""
    return ZoneInfo(validate_iana_timezone(tz_name))


def today_in_timezone(tz_name: str, now: datetime | None = None) -> date:
    """Return the local calendar date for the given instant in tz_name."""
    ref = ensure_utc(now) if now is not None else utc_now()
    return ref.astimezone(get_zoneinfo(tz_name)).date()


def local_day_bounds_utc(start_date: date, end_date: date, tz_name: str) -> tuple[datetime, datetime]:
    """Return inclusive start-of-start_date and exclusive start-of-(end_date+1) in UTC."""
    tz = get_zoneinfo(tz_name)
    start_local = datetime.combine(start_date, time.min, tzinfo=tz)
    end_local = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=tz)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def resolve_local_datetime_to_utc(target_date: date, target_time: time, tz_name: str) -> tuple[datetime, bool]:
    """Convert a local date+time to UTC, returning (utc_dt, is_ambiguous_or_nonexistent).

    Checks fold=0 vs fold=1 round-trip to detect DST gaps or folds without silently guessing.
    """
    tz = get_zoneinfo(tz_name)
    naive = datetime.combine(target_date, target_time)
    dt0 = naive.replace(tzinfo=tz, fold=0)
    dt1 = naive.replace(tzinfo=tz, fold=1)
    u0 = dt0.astimezone(timezone.utc)
    u1 = dt1.astimezone(timezone.utc)

    # Check DST gap (non-existent wall time): round-trip differs from naive
    rt0 = u0.astimezone(tz).replace(tzinfo=None)
    if rt0 != naive:
        return u0, True

    # Check DST fold (ambiguous repeated wall time)
    if u0 != u1:
        return u0, True

    return u0, False
