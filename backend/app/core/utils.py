from datetime import datetime, timezone


def utc_now() -> datetime:
    """Current time as a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def escape_like(term: str) -> str:
    """Make % and _ match literally instead of acting as SQL wildcards."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def as_aware(value: datetime) -> datetime:
    """SQLite returns naive datetimes; they are always UTC."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def to_iso(value: datetime | None) -> str | None:
    return as_aware(value).isoformat() if value is not None else None
