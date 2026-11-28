"""The calculator must give the arithmetic answer and nothing else."""

import pytest

from src.agents.tools.calculator import calculate


def test_growth_is_computed_exactly():
    result = calculate("(162211.95 - 155916.86) / 155916.86 * 100")

    assert result["value"] == pytest.approx(4.0375, abs=1e-4)


def test_a_negative_change_keeps_its_sign():
    result = calculate("(26384.85 - 28055.11) / 28055.11 * 100")

    assert result["value"] == pytest.approx(-5.9535, abs=1e-4)


def test_names_and_calls_are_rejected():
    assert "error" in calculate("__import__('os').system('id')")
    assert "error" in calculate("revenue * 2")


def test_division_by_zero_is_an_error_not_a_crash():
    assert "error" in calculate("1 / 0")


def test_a_huge_exponent_is_rejected():
    assert "error" in calculate("9 ** 9999")


def test_an_empty_expression_is_an_error():
    assert "error" in calculate("   ")
