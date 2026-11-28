"""UTC timestamps without the deprecated ``datetime.utcnow()``.

The database columns are naive ``DateTime`` (no timezone), so these helpers
return naive UTC values. That is identical to ``datetime.utcnow()`` for every
caller, but does not emit the Python 3.12+ deprecation warning.
"""

from datetime import datetime, timezone


def utcnow() -> datetime:
    """Current UTC time as a naive datetime (what the columns store)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def utcnow_iso() -> str:
    """Current UTC time as an ISO 8601 string."""
    return utcnow().isoformat()
