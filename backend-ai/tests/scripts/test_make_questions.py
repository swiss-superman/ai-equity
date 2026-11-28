"""Gold selection: one unambiguous row, in the same unit and basis."""

from scripts.make_questions import (
    EPS,
    NET_PROFIT,
    REVENUE,
    _abstention,
    _attributable_pair,
    _cell,
    _choose,
    _column_pairs,
    _common_basis,
    _metric_basis,
    _metric_for,
    _normalise_label,
    _pair_values,
    _pairs,
    _plausible_pair,
    _strip_year,
    _unit_factor,
    _unit_name,
    _value,
)


def _word(text, x0, x1=None, y=10.0):
    return (x0, y, x1 if x1 is not None else x0 + 20, y + 8, text, 0, 0, 0)


def _line(*words):
    return list(words)


def _fact(
    metric="revenue",
    basis="standalone",
    value=100.0,
    priority=0,
    page=10,
    year=2025,
    unit="crore",
    prior=None,
    phrase="revenue from operations",
    statement=True,
):
    return {
        "ticker": "H",
        "company": "H",
        "metric": metric,
        "basis": basis,
        "current": value,
        "prior": value - 10 if prior is None else prior,
        "label_priority": priority,
        "page_number": page,
        "page_end": page,
        "statement_page": statement,
        "year": year,
        "fy": f"FY{year}",
        "phrase": phrase,
        "gold_value": value,
        "prior_value": value - 10 if prior is None else prior,
        "gold_unit": unit,
        "gold_pages": [page],
        "gold_text": "Revenue from operations",
        "question": f"What did H report in FY{year}?",
        "derived": False,
    }


def test_a_percentage_is_not_a_money_value():
    assert _value("7%") is None
    assert _value("(1,234)") is None
    assert _value("₹1,234.50") == 1234.50
    assert _value("61,469") == 61469.0


def test_labels_lose_note_numbers_and_trailing_brackets():
    assert _normalise_label("Revenue from operations 25") == "revenue from operations"
    assert _normalise_label("PROFIT FOR THE YEAR (A)") == "profit for the year"
    assert _normalise_label("PROFIT FOR THE YEAR (C=A+B)") == "profit for the year"
    assert _normalise_label("Basic EPS (`) (i)/(iv)") == "basic eps"


def test_a_loss_row_normalises_to_profit():
    assert (
        _normalise_label("(IX) Profit/(loss) for the year (VII - VIII)")
        == "profit for the year"
    )
    assert (
        _normalise_label("Profit / (loss) for the year (VII - VIII)")
        == "profit for the year"
    )


def test_a_merged_side_by_side_line_matches_its_suffix_label():
    metric, matched = _metric_for(
        "Non-Current Assets Revenue from Operations 23 71,894.97", ""
    )

    assert metric is REVENUE
    assert matched == "revenue from operations"


def test_total_income_is_recognised_but_ranked_below_operations():
    metric, matched = _metric_for("III Total Income (I+II)", "")

    assert metric is REVENUE
    assert matched == "total income"


def test_a_basic_eps_header_carries_to_the_row_below():
    metric, matched = _metric_for("Basic (in `)", "Earnings per equity share")

    assert metric is EPS
    assert matched == "basic"


def test_a_profit_row_from_continuing_operations_is_not_the_total():
    assert _metric_for("PROFIT FOR THE YEAR FROM CONTINUING OPERATIONS (A)", "") is None


def test_the_unit_is_read_from_every_declaration_form():
    assert _unit_factor([_line(_word("in", 0), _word("₹", 20), _word("crores", 30))]) == 1.0
    assert _unit_factor([_line(_word("(in", 0), _word("`", 20), _word("million)", 30))]) == 0.1
    assert _unit_factor([_line(_word("(H", 0), _word("Million)", 20))]) == 0.1
    assert _unit_factor([_line(_word("`", 0), _word("Mn", 20))]) == 0.1
    assert _unit_factor([_line(_word("`", 0), _word("Crore", 20))]) == 1.0
    assert _unit_factor([_line(_word("Revenue", 0), _word("increased", 30))]) is None


def _text_line(text):
    return [(0.0, 0.0, 0.0, 0.0, word) for word in text.split()]


def test_the_owners_share_of_profit_is_read_when_printed():
    lines = [
        _text_line("Profit attributable to:"),
        _text_line("Owners of the Company 10,649 10,277"),
    ]

    assert _attributable_pair(lines) == ("10,649", "10,277")


def test_a_one_line_attributable_row_ignores_its_note_number():
    lines = [
        _text_line(
            "IV Consolidated Net Profit for the Year Attributable to Group "
            "18.1 28,055.11 26,386.20"
        )
    ]

    assert _attributable_pair(lines) == ("28,055.11", "26,386.20")


def test_comprehensive_income_and_brought_forward_are_not_net_profit():
    lines = [
        _text_line(
            "Total Comprehensive income attributable to: "
            "Owners of the Company 10,630 10,302"
        ),
        _text_line(
            "Brought forward consolidated profit attributable to the Group "
            "65,281.17 47,769.25"
        ),
    ]

    assert _attributable_pair(lines) is None


def test_the_printed_unit_is_reported_for_display():
    assert _unit_name(1.0) == "crore"
    assert _unit_name(0.1) == "million"
    assert _unit_name(0.01) == "lakh"
    assert _unit_name(None) == "crore"


def test_year_columns_are_pairs_with_the_current_year_first():
    header = _line(
        _word("March", 100), _word("2025", 200),
        _word("March", 300), _word("2024", 400),
    )

    assert _column_pairs([header], 2025) == [(210.0, 410.0)]


def test_axis_bank_date_headers_are_year_columns():
    header = _line(_word("31-03-2025", 100), _word("31-03-2024", 300))

    assert _column_pairs([header], 2025) == [(110.0, 310.0)]


def test_prose_mentioning_two_years_is_not_a_header():
    prose = _line(
        _word("compared", 100), _word("with", 200),
        _word("2024", 300), _word("and", 400), _word("2025", 500),
    )

    assert _column_pairs([prose], 2025) == []


def test_a_value_is_found_when_the_header_sits_left_of_the_numbers():
    # Maruti's note header is at x=395 but its numbers are right-aligned at 466.
    row = _line(
        _word("Basic", 100), _word("earnings", 140),
        _word("443.86", 460), _word("431.08", 525),
    )

    assert _cell(row, 395.0)[4] == "443.86"
    assert _pair_values(row, 395.0, 535.0)[0][4] == "443.86"


def test_two_numbers_in_the_wide_window_are_not_attributed():
    row = _line(_word("22", 320), _word("1,519,001", 450), _word("1,409,326", 540))

    assert _cell(row, 395.0) is None


def test_an_implausible_year_on_year_ratio_is_rejected():
    assert _plausible_pair(22, 431.08) is False
    assert _plausible_pair(61975, 59676) is True
    assert _plausible_pair(43571.3, 42651.7) is True


def test_two_values_for_one_metric_are_ambiguous_and_dropped():
    facts = [
        _fact(value=11020, page=141),
        _fact(value=15427, page=141),
    ]

    assert _choose(facts, "standalone") is None


def test_the_lowest_priority_label_wins():
    facts = [
        _fact(value=62934, priority=3, page=141),
        _fact(value=61975, priority=0, page=141),
    ]

    assert _choose(facts, "standalone")["current"] == 61975


def test_choose_respects_the_basis():
    facts = [_fact(value=61975, basis="standalone"), _fact(value=64468, basis="consolidated")]

    assert _choose(facts, "consolidated")["current"] == 64468
    assert _choose(facts, "standalone")["current"] == 61975


def test_a_statement_row_beats_a_highlights_row():
    facts = [
        _fact(value=663262, statement=False, page=48),
        _fact(value=137846, statement=True, page=298),
    ]

    assert _choose(facts, "standalone")["current"] == 137846


def test_a_note_is_only_used_for_eps_when_the_statement_is_silent():
    facts = [_fact(metric="eps", value=45.30, statement=False, page=166)]

    assert _choose(facts, "standalone") is None
    assert _choose(facts, "standalone", allow_fallback=True)["current"] == 45.30


def test_basic_eps_beats_diluted_eps():
    facts = [
        _fact(metric="eps", value=90.72, priority=0),
        _fact(metric="eps", value=90.18, priority=1),
    ]

    assert _choose(facts, "standalone")["current"] == 90.72


def test_common_basis_prefers_standalone():
    per_year = {
        2025: [_fact(basis="standalone"), _fact(basis="consolidated")],
        2026: [_fact(basis="standalone"), _fact(basis="consolidated")],
    }

    assert _common_basis(per_year) == "standalone"


def test_common_basis_is_none_when_the_years_disagree():
    per_year = {
        2025: [_fact(basis="consolidated")],
        2026: [_fact(basis="standalone")],
    }

    assert _common_basis(per_year) is None


def test_common_basis_accepts_an_unlabelled_page_consistently():
    per_year = {2025: [_fact(basis="")], 2026: [_fact(basis="")]}

    assert _common_basis(per_year) == ""


def test_basis_is_chosen_per_metric():
    per_year = {
        2025: [
            _fact(metric="revenue", basis="consolidated"),
            _fact(metric="eps", basis="standalone"),
        ],
        2026: [
            _fact(metric="revenue", basis="consolidated"),
            _fact(metric="eps", basis="standalone"),
        ],
    }

    assert _metric_basis(per_year, "revenue") == "consolidated"
    assert _metric_basis(per_year, "eps") == "standalone"


def test_strip_year_turns_the_pair_into_an_unfiltered_question():
    assert _strip_year(
        "What did Hindustan Unilever report as revenue in FY2026?"
    ) == "What did Hindustan Unilever report as revenue in its annual report?"


def test_pairs_require_two_years_with_different_values_and_one_basis():
    by_filing = {
        "H:2025": [_fact(value=59000, year=2025, page=60)],
        "H:2026": [_fact(value=60000, year=2026, page=62, prior=59000)],
    }

    pairs = _pairs(by_filing, limit=10)

    assert len(pairs) == 1
    assert [question["year"] for question in pairs[0]["questions"]] == [2025, 2026]


def test_a_pair_with_different_bases_is_dropped():
    by_filing = {
        "H:2025": [_fact(value=59000, year=2025, basis="consolidated")],
        "H:2026": [_fact(value=60000, year=2026, basis="standalone", prior=59000)],
    }

    assert _pairs(by_filing, limit=10) == []


def test_a_pair_with_the_same_value_is_dropped():
    by_filing = {
        "H:2025": [_fact(value=60000, year=2025)],
        "H:2026": [_fact(value=60000, year=2026, prior=60000)],
    }

    assert _pairs(by_filing, limit=10) == []


def test_a_pair_with_a_restated_comparative_is_dropped():
    by_filing = {
        "H:2025": [_fact(value=61469, year=2025)],
        "H:2026": [_fact(value=61975, year=2026, prior=59676)],
    }

    assert _pairs(by_filing, limit=10) == []


def test_a_pair_with_a_different_row_definition_is_dropped():
    by_filing = {
        "H:2025": [_fact(value=151900, year=2025, phrase="revenue from operations")],
        "H:2026": [
            _fact(
                value=183266,
                year=2026,
                prior=152868,
                phrase="total revenue",
            )
        ],
    }

    assert _pairs(by_filing, limit=10) == []


def test_abstention_asks_each_company_once():
    filings = [
        {"ticker": "H", "company": "H", "fiscal_year": "2025"},
        {"ticker": "H", "company": "H", "fiscal_year": "2026"},
        {"ticker": "I", "company": "I", "fiscal_year": "2025"},
    ]

    questions = _abstention(filings)

    assert [question["ticker"] for question in questions] == ["H", "I"]
    assert all(question["expect_abstention"] for question in questions)


def test_rounding_in_the_comparative_does_not_drop_the_pair():
    by_filing = {
        "H:2025": [_fact(value=43571.3, year=2025, basis="consolidated")],
        "H:2026": [
            _fact(value=44873.0, year=2026, basis="consolidated", prior=43572.0)
        ],
    }

    assert len(_pairs(by_filing, limit=10)) == 1
