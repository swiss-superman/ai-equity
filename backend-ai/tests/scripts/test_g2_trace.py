"""Helpers used by the G2 trace output."""

from scripts.g2_trace import _short


def test_short_keeps_short_text_intact():
    assert _short("hello", 10) == "hello"


def test_short_truncates_and_reports_the_remainder():
    out = _short("abcdefghij", 4)

    assert out.startswith("abcd...")
    assert "+6 chars" in out


def test_short_serialises_dicts():
    assert _short({"a": 1}, 100) == '{"a": 1}'
