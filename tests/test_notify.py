"""Deal text and listing formatting."""

import io

from scraper.notify import format_deal_listing, format_deal_text, notify_deal
from scraper.runner import MatchedDeal


def deal(**overrides):
    values = {
        "source": "Newegg",
        "category": "RAM",
        "title": "Corsair Vengeance LPX 32GB DDR4-3200",
        "price": 120.0,
        "price_with_tax": 129.29,
        "discount": 60.0,
        "units": 32,
        "price_per_unit": 3.75,
        "url": "https://example.test/ram",
        "condition": "New",
        "is_new_low": False,
        "is_alert": False,
    }
    values.update(overrides)
    return MatchedDeal(**values)


def test_plain_deal_text_has_the_summary_then_the_url():
    text = format_deal_text(deal())
    assert text == (
        "[RAM] Corsair Vengeance LPX 32GB DDR4-3200 - $120 (+tax $129.29) - $60 off - Newegg\n"
        "https://example.test/ram"
    )


def test_alert_deal_gets_the_banner():
    assert format_deal_text(deal(is_alert=True)).startswith("\U0001f6a8 [ALERT] \U0001f6a8\n")


def test_unconfirmed_discount_says_so():
    assert " - discount unconfirmed" in format_deal_text(deal(discount=None))


def test_used_condition_is_shown_in_brackets():
    assert "[RAM] [Used] " in format_deal_text(deal(condition="Used"))


def test_record_low_uppercases_the_summary_but_never_the_url():
    text = format_deal_text(deal(is_new_low=True, url="https://example.test/CaseSensitive/ASIN"))
    assert "\u2b50 RECORD LOW \u2b50" in text
    assert "CORSAIR VENGEANCE LPX 32GB DDR4-3200" in text
    # Retailers use case-sensitive URL segments; a mangled link would break the
    # one thing a notification must always do.
    assert text.endswith("https://example.test/CaseSensitive/ASIN")


def test_listing_renders_every_field_vertically():
    lines = format_deal_listing(deal()).splitlines()
    labels = [line.split(" : ")[0].strip() for line in lines]
    assert labels == [
        "Source",
        "Category",
        "Title",
        "Price",
        "PriceWithTax",
        "Discount",
        "Units",
        "PricePerUnit",
        "Url",
        "Condition",
        "IsNewLow",
        "IsAlert",
        "Image",
    ]
    # Label column is as wide as the longest field name ("PriceWithTax"),
    # Keep the compact, human-readable listing format stable.
    assert "IsAlert      : True" in format_deal_listing(deal(is_alert=True))
    # Whole-number prices render without a trailing decimal.
    assert "Price        : 120" in format_deal_listing(deal())


def test_notify_prints_the_configured_title_then_the_deal():
    stream = io.StringIO()
    notify_deal(deal(), "PC Deal Watcher", stream)
    lines = stream.getvalue().splitlines()
    assert lines[0] == "PC Deal Watcher"
    assert lines[1].startswith("[RAM] Corsair Vengeance LPX 32GB")
    assert lines[2] == "https://example.test/ram"
