"""Source adapters and HTML/JSON parsers, exercised only with local fixtures."""

import json
from pathlib import Path

import pytest

from scraper.config import load_config, repo_root
from scraper.browser import BrowserError
from scraper.sources import (
    BrowserSearchSource,
    DEFAULT_REDDIT_USER_AGENT,
    EbaySource,
    FixtureSource,
    RawDeal,
    SourceHub,
    SourceUnavailable,
    build_source_hub,
    fetch_rendered_html,
    load_fixture,
    parse_amazon_html,
    parse_bestbuy_html,
    parse_ebay_html,
    parse_microcenter_html,
    parse_newegg_html,
    parse_reddit_payload,
    parse_slickdeals_rss,
    parse_woot_payload,
)


ROOT = repo_root()
FIXTURES = ROOT / "tests" / "fixtures"
EXAMPLE = ROOT / "config.example.json"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_newegg_parser_keeps_stable_ids_and_card_fields():
    deals = parse_newegg_html(fixture("newegg-psu.html"))

    assert len(deals) == 44
    assert deals[0].source == "Newegg"
    assert deals[0].id.endswith("/p/N82E16817959010")
    assert deals[0].price == 109.90
    assert deals[0].image.endswith("17-959-010-09.png")
    assert any(deal.title.startswith("Open Box") for deal in deals)


def test_microcenter_parser_scopes_images_to_their_cards():
    deals = parse_microcenter_html(fixture("microcenter-ram.html"))

    assert len(deals) == 24
    memory = next(deal for deal in deals if deal.id == "636569")
    assert "32GB" in memory.title
    assert memory.price == 279.99
    assert memory.image.endswith("0636569_267401_TTN4.jpg")


def test_bestbuy_parser_skips_missing_prices_and_normalizes_ids():
    deals = parse_bestbuy_html(fixture("bestbuy-gpu.html"))

    assert len(deals) == 9
    assert deals[1].id == "J3P7TXRPQX"
    assert deals[1].price == 1049.99
    assert deals[-1].image is None


def test_amazon_parser_uses_asin_urls_and_reads_all_cards():
    deals = parse_amazon_html(fixture("amazon-gpu.html"))

    assert len(deals) == 19
    assert deals[0].id == "B0DS6V7L5M"
    assert deals[0].url == "https://www.amazon.com/dp/B0DS6V7L5M"
    assert deals[0].price == 1009.99
    assert deals[0].image.startswith("https://m.media-amazon.com/")


def test_ebay_parser_applies_shipping_and_seller_gates():
    deals = parse_ebay_html(fixture("ebay-search.html"))

    assert len(deals) == 2
    assert deals[0].id == "227284216187"
    assert deals[0].price == 484.98  # item price plus delivery
    assert all("Shop on eBay" not in deal.title for deal in deals)


def test_ebay_description_layer_fails_closed_on_for_parts_text():
    good = fixture("ebay-description.html")
    bad = fixture("ebay-description-forparts.html")
    source = EbaySource(fetch_html=lambda url, timeout: bad if url.endswith("bad") else good)

    assert source.item_is_for_parts("good") is False
    assert source.item_is_for_parts("bad") is True


def test_browser_search_source_reuses_url_and_parser_plumbing():
    calls = []

    def render(url, timeout, **options):
        calls.append((url, timeout, options))
        return "<article>rendered</article>"

    source = BrowserSearchSource(
        name="Example",
        url_template="https://example.test/search?q={query}",
        parser=lambda html: [RawDeal(source="Example", id="1", title=html)],
        timeout=17,
        fetch_html=render,
        browser_options={"wait_ms": 750, "wait_for": ".result", "user_agent": "Example/1.0"},
    )

    deals = source.fetch("ryzen 7")

    assert deals[0].title == "<article>rendered</article>"
    assert calls == [
        (
            "https://example.test/search?q=ryzen+7",
            17,
            {"wait_ms": 750, "wait_for": ".result", "user_agent": "Example/1.0"},
        )
    ]


def test_rendered_fetch_uses_system_browser_options(monkeypatch):
    calls = []

    class FakeDriver:
        page_source = "<html>"

        def set_page_load_timeout(self, timeout):
            calls.append(("timeout", timeout))

        def get(self, url):
            calls.append(("get", url))

        def quit(self):
            calls.append(("quit",))

    def build(browser, **options):
        calls.append(("build", browser, options))
        return FakeDriver()

    monkeypatch.setattr("scraper.browser._build_driver", build)
    monkeypatch.setattr(
        "scraper.browser._wait_for_selector",
        lambda driver, selector, timeout: calls.append(("wait", selector, timeout)),
    )

    assert fetch_rendered_html(
        "https://example.test/results",
        timeout=17,
        wait_ms=0,
        wait_for=".result",
        user_agent="Example/1.0",
        browser="edge",
        headless=False,
        user_data_dir="profiles/example",
    ) == "<html>"
    assert calls == [
        (
            "build",
            "edge",
            {
                "headless": False,
                "user_agent": "Example/1.0",
                "user_data_dir": "profiles/example",
                "debugger_address": None,
            },
        ),
        ("timeout", 17.0),
        ("get", "https://example.test/results"),
        ("wait", ".result", 15.0),
        ("quit",),
    ]


def test_browser_source_converts_renderer_errors_to_source_unavailable():
    source = BrowserSearchSource(
        name="Example",
        url_template="https://example.test/search?q={query}",
        parser=lambda html: [],
        fetch_html=lambda url, **options: (_ for _ in ()).throw(BrowserError("browser missing")),
    )

    with pytest.raises(SourceUnavailable, match="browser missing"):
        source.fetch("query")


def test_woot_parser_handles_nested_prices_and_discount():
    deals = parse_woot_payload(json.loads(fixture("woot.json")))

    assert len(deals) == 4
    assert deals[0].price == 179.99
    assert deals[0].discount == 80.0
    assert deals[0].image.endswith("rm1200x.jpg")


def test_source_hub_builds_all_python_adapters_without_network(tmp_path):
    user = tmp_path / "config.json"
    user.write_text(
        json.dumps(
            {
                "sources": {
                    "options": {
                        "MicroCenter": {"browser": {"waitMs": 5000, "waitFor": ".product-card"}}
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    config = load_config(user, EXAMPLE)
    hub = build_source_hub(config)

    assert hub.for_adapter("reddit").user_agent == DEFAULT_REDDIT_USER_AGENT
    assert hub.for_adapter("newegg").__class__.__name__ == "NeweggSource"
    microcenter = hub.for_adapter("microcenter")
    assert microcenter.__class__.__name__ == "MicroCenterSource"
    assert microcenter.browser_options == {
        "browser": "auto",
        "headless": True,
        "wait_ms": 5000,
        "wait_for": ".product-card",
    }
    assert hub.for_adapter("bestbuy").__class__.__name__ == "BestBuySource"
    assert hub.for_adapter("amazon").__class__.__name__ == "AmazonSource"
    assert hub.for_adapter("ebay").__class__.__name__ == "EbaySource"


def test_fixture_rejects_non_object_entries(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps([{"source": "Reddit"}, "not a deal"]), encoding="utf-8")

    with pytest.raises(SourceUnavailable, match="entry 1"):
        load_fixture(path)


def test_fixture_source_filters_source_and_query():
    items = [
        RawDeal(source="Reddit", id="r1", title="feed item"),
        RawDeal(source="Newegg", id="n1", title="ram item", query="32gb ddr4 ram"),
    ]

    assert [deal.id for deal in FixtureSource(items, "Reddit").fetch()] == ["r1"]
    assert [deal.id for deal in FixtureSource(items, "Newegg").fetch("32gb ddr4 ram")] == ["n1"]
