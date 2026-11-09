"""Pricing, tax, discount, and per-unit calculations."""

import pytest

from scraper.pricing import discount_amount, price_per_unit, price_with_tax


def test_price_with_tax_applies_the_rate_and_rounds_to_cents():
    assert price_with_tax(100, 0.07738) == 107.74


def test_price_with_tax_handles_a_zero_rate():
    assert price_with_tax(50, 0) == 50


def test_price_per_unit_computes_price_per_gb():
    assert price_per_unit(80, 32) == 2.5


def test_price_per_unit_is_none_without_units():
    assert price_per_unit(80, 0) is None
    assert price_per_unit(80, None) is None


@pytest.mark.parametrize(
    "text,current,expected",
    [
        ("RM1200x $189.99 ($60 off)", 189.99, 60),
        ("32GB DDR4 $120 (-$55)", 120, 55),
        ("save $75 today", 200, 75),
        ("was $300 now $220", 220, 80),
        ("20% off", 160, 40),
        ("20% OFF", 160, 40),
    ],
)
def test_discount_amount_parsing(text, current, expected):
    assert discount_amount(text, current) == expected


def test_discount_amount_is_none_when_nothing_is_parseable():
    assert discount_amount("great PSU on sale", 150) is None
    assert discount_amount("", 150) is None


def test_discount_amount_ignores_a_stated_original_price_below_the_current_one():
    assert discount_amount("was $100 now $150", 150) is None
