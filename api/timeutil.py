"""Time helpers. SQLite gives datetimes back without a timezone; everything stored is UTC."""
from datetime import datetime, timedelta, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(dt):
    """Naive datetimes from SQLite are UTC; make them aware so they compare with utcnow()."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def iso(dt):
    dt = as_utc(dt)
    return dt.isoformat() if dt else None


def parse_iso(value: str):
    """ISO 8601 -> aware UTC datetime. Accepts a trailing 'Z' (Python 3.10 does not)."""
    if not value:
        return None
    v = value.strip()
    if v.endswith("Z") or v.endswith("z"):
        v = v[:-1] + "+00:00"
    return as_utc(datetime.fromisoformat(v))


def local_time(now_utc: datetime, tz_name: str = None, offset_minutes: int = 0) -> datetime:
    """The family's wall-clock time. Tries the IANA zone first (DST-correct); the slim
    Docker image may have no tz database, so a fixed UTC offset is the fallback."""
    now_utc = as_utc(now_utc)
    if tz_name:
        try:
            from zoneinfo import ZoneInfo
            return now_utc.astimezone(ZoneInfo(tz_name))
        except Exception:
            pass
    return now_utc.astimezone(timezone(timedelta(minutes=int(offset_minutes or 0))))
