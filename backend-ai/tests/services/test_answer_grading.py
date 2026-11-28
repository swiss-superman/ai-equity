"""Grading must compare values, not formatting."""

import pytest

from src.services import answer_grading as g


def _one(text):
    numbers = g.parse_numbers(text)
    assert len(numbers) == 1, numbers
    return numbers[0]


def test_indian_grouped_crore():
    number = _one("Revenue was ₹ 1,23,456 crore.")

    assert number.value == pytest.approx(123456)
    assert number.unit == "crore"


def test_western_grouped_crore_with_rs_prefix():
    number = _one("Revenue was Rs. 1,234,567 crore.")

    assert number.value == pytest.approx(1234567)
    assert number.unit == "crore"


def test_percent_and_per_cent_are_the_same_unit():
    assert _one("grew 7.5%").unit == "percent"
    assert _one("grew 7.5 per cent").unit == "percent"
    assert _one("grew 7.5 percent").unit == "percent"


def test_lakh_multiplies_to_crore():
    number = _one("₹ 60,000 lakh")

    assert number.value == pytest.approx(600)
    assert number.unit == "crore"


def test_lakh_crore_is_one_hundred_thousand_crore():
    number = _one("₹ 1.5 lakh crore")

    assert number.value == pytest.approx(150_000)
    assert number.unit == "crore"


def test_per_share_is_its_own_unit():
    number = _one("a dividend of ₹10 per share")

    assert number.value == pytest.approx(10)
    assert number.unit == "inr_per_share"


def test_a_count_is_recognised_from_its_noun():
    number = _one("the company had 12,345 employees")

    assert number.value == pytest.approx(12345)
    assert number.unit == "count"


def test_a_year_is_bare_not_a_count():
    number = _one("in FY2025 the company grew")

    assert number.unit == "bare"


def test_match_numeric_accepts_a_different_rendering():
    assert g.match_numeric(
        "Revenue from operations was Rs 60,000 crore.", 60000, "crore"
    )


def test_match_numeric_rejects_a_missing_unit():
    assert not g.match_numeric("Revenue was 60,000.", 60000, "crore")


def test_match_numeric_uses_a_relative_tolerance():
    assert g.match_numeric("margin was 7.04%", 7.0, "percent", rel_tol=0.01)
    assert not g.match_numeric("margin was 7.4%", 7.0, "percent", rel_tol=0.01)


def test_match_numeric_accepts_a_bare_count():
    assert g.match_numeric("It employed 12,345 people.", 12345, "count")


def test_a_year_does_not_match_a_count():
    assert not g.match_numeric("In 2025 the company grew.", 2025, "count")


def test_eps_matches_a_rupee_quote_and_a_bare_value():
    assert g.match_numeric("basic EPS of ₹85.28", 85.28, "per_share")
    assert g.match_numeric("EPS was 85.28", 85.28, "per_share")
    assert g.match_numeric("EPS of ₹85.28 per share", 85.28, "per_share")
    assert not g.match_numeric("EPS was 84.77", 85.28, "per_share")


def test_a_different_net_profit_line_is_not_rounding():
    # Total net profit vs the portion attributable to the group: 0.2% apart,
    # and a different figure. The crore band must reject it.
    assert not g.match_numeric(
        "net profit of ₹28,055.11 crore", 28111.74, "crore"
    )
    assert g.match_numeric("net profit of ₹28,111.74 crore", 28111.74, "crore")


def test_a_rounded_percentage_is_accepted():
    assert g.match_numeric("growth of 12.97%", 12.9919, "percent")
    assert not g.match_numeric("growth of 8.31%", 4.0375, "percent")


def test_a_decline_written_in_words_carries_a_negative_sign():
    assert g.match_numeric(
        "net profit decreased by 6% from the previous year", -5.9535, "percent"
    )
    assert g.match_numeric(
        "profit fell 5.95% year on year", -5.9535, "percent"
    )
    assert not g.match_numeric(
        "net profit increased by 6% from the previous year", -5.9535, "percent"
    )


def test_a_page_range_covers_both_ends():
    assert g.page_citations("Revenue grew (pages 492–493).") == [492, 493]
    assert 146 in g.page_citations("see pages 145-150")
    assert g.page_citations("page 62 and pp. 63-64") == [63, 64, 62]


def test_page_citations_are_deduplicated():
    assert g.page_citations("Revenue grew (page 62). See page 62 and p. 63.") == [
        62,
        63,
    ]


def test_page_match_accepts_the_span():
    assert g.page_match([63], 62, 63)
    assert not g.page_match([61], 62, 63)


def test_abstention_phrases_are_recognised():
    assert g.looks_abstained("The filing does not contain that figure.")
    assert g.looks_abstained("I could not find a revenue figure for FY2019.")
    assert g.looks_abstained(
        "I was unable to retrieve the revenue figure for FY2019 from the filings."
    )
    assert not g.looks_abstained("Revenue grew 20% to ₹80,000 crore (page 12).")


def test_plural_units_are_the_same_unit():
    """Models write "crores"; the multiplier must not depend on the plural."""
    assert g.match_numeric("net profit of ₹28,055.11 crores", 28055.11, "crore")
    assert g.match_numeric("total income of 162,211.95 Crores", 162211.95, "crore")
    assert g.match_numeric("revenue of Rs 43,571.3 crs", 43571.3, "crore")
    assert g.match_numeric("₹1.5 lakh crores", 150000, "crore")
    assert g.match_numeric("₹2.5 lakh crore", 250000, "crore")
