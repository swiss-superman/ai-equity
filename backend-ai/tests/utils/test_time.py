"""The UTC helper that replaced the deprecated ``datetime.utcnow``."""

from datetime import datetime, timezone

from src.utils.time import utcnow, utcnow_iso


def test_utcnow_is_naive_utc():
    value = utcnow()

    assert value.tzinfo is None
    expected = datetime.now(timezone.utc).replace(tzinfo=None)
    assert abs((expected - value).total_seconds()) < 5


def test_utcnow_iso_round_trips():
    parsed = datetime.fromisoformat(utcnow_iso())

    assert parsed.tzinfo is None
    assert abs((utcnow() - parsed).total_seconds()) < 5


def test_models_use_the_helper_not_datetime_utcnow():
    from src.db.models import Company

    for column in ("created_at", "updated_at"):
        default = Company.__table__.c[column].default
        assert default.arg.__module__ == "src.utils.time"
        assert default.arg.__name__ == "utcnow"

    updated = Company.__table__.c.updated_at.onupdate
    assert updated.arg.__module__ == "src.utils.time"
