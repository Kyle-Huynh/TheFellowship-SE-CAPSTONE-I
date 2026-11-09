"""Runner coverage: gates, dedupe, state, and the offline dry-run path.

No network, no browser, no credentials, or toast module is needed here: the
fixture adapter stands in for live sources.
"""

import csv
import io
import json

from scraper.config import load_config, repo_root
from scraper.runner import main, run_once
from scraper.sources import SourceHub, UnavailableSource, build_source_hub

EXAMPLE = repo_root() / "config.example.json"
FIXTURE = repo_root() / "tests" / "fixtures" / "deals-sample.json"


def make_config(tmp_path, overrides=None):
    user = tmp_path / "config.json"
    user.write_text(json.dumps(overrides or {}), encoding="utf-8")
    return load_config(user, EXAMPLE)


def titles(result):
    return [deal.title for deal in result.matched]


def test_fixture_dry_run_reports_the_matching_pc_deals(tmp_path):
    config = make_config(tmp_path)
    hub = build_source_hub(config, fixture_path=FIXTURE)
    out = io.StringIO()

    result = run_once(config, hub, dry_run=True, root=tmp_path, out=out)

    assert any("Corsair Vengeance LPX 32GB" in title for title in titles(result))
    assert any("GIGABYTE B550 Eagle WIFI6 AM4 Motherboard" in title for title in titles(result))
    # The 1200W PSU matches the PC matcher's PSU branch but PSU is not in the
    # configured category list, so the allow-list gate drops it.
    assert not any("Corsair RM1200x" in title for title in titles(result))
    # Laptop SODIMM RAM is a real standalone product but explicitly not wanted.
    assert not any("SODIMM" in title for title in titles(result))
    # The 5060 Ti is over the GPU price ceiling.
    assert not any("RTX 5060 Ti" in title for title in titles(result))
    assert len(result.matched) == 2

    text = out.getvalue()
    assert "IsAlert" in text
    assert "Category" in text


def test_ram_match_carries_units_tax_and_the_alert_banner(tmp_path):
    config = make_config(tmp_path)
    hub = build_source_hub(config, fixture_path=FIXTURE)

    result = run_once(config, hub, dry_run=True, root=tmp_path, out=io.StringIO())

    ram = next(deal for deal in result.matched if deal.category == "RAM")
    assert (ram.units, ram.price_per_unit) == (32, 3.75)
    assert ram.price_with_tax == 129.29
    # config.example.json's exact-32GB RAM rule produces the banner.
    assert ram.is_alert is True


def test_generic_mode_retargets_the_whole_run(tmp_path):
    config = make_config(
        tmp_path,
        {
            "matching": {
                "mode": "generic",
                "generic": {
                    "categories": {
                        "Airplane": {
                            "query": "cessna 172 for sale",
                            "includeAny": ["cessna 172", "piper pa-28"],
                            "includeAll": [],
                            "excludeAny": ["for parts", "rc plane", "model kit"],
                            "units": {"pattern": r"(\d{2,4})\s*hp", "label": "hp"},
                        }
                    }
                },
            },
            "priceCeilings": {"Airplane": 60000},
        },
    )
    hub = build_source_hub(config, fixture_path=FIXTURE)

    result = run_once(config, hub, dry_run=True, root=tmp_path, out=io.StringIO())

    assert titles(result) == ["1976 Cessna 172M Skyhawk, 180hp, IFR equipped"]
    plane = result.matched[0]
    assert (plane.category, plane.units, plane.is_alert) == ("Airplane", 180, True)


def test_within_batch_duplicates_collapse_to_one_deal(tmp_path):
    duplicated = tmp_path / "dupes.json"
    item = {
        "source": "Reddit",
        "id": "r-ram",
        "title": "[RAM] Corsair Vengeance LPX 32GB (2x16GB) DDR4-3200",
        "price": 120.0,
        "discount": 60,
        "url": "https://example.test/ram",
    }
    duplicated.write_text(json.dumps([item, dict(item)]), encoding="utf-8")

    config = make_config(tmp_path)
    hub = build_source_hub(config, fixture_path=duplicated)

    result = run_once(config, hub, dry_run=True, root=tmp_path, out=io.StringIO())

    assert len(result.matched) == 1
    assert result.new_ids == ["Reddit:r-ram"]


def test_items_already_seen_are_skipped(tmp_path):
    (tmp_path / "seen.json").write_text(json.dumps(["Reddit:r-ram"]), encoding="utf-8")
    config = make_config(tmp_path)
    hub = build_source_hub(config, fixture_path=FIXTURE)

    result = run_once(config, hub, dry_run=True, root=tmp_path, out=io.StringIO())

    assert not any("Corsair Vengeance LPX 32GB" in title for title in titles(result))


def test_discount_floor_gate_drops_small_discounts(tmp_path):
    config = make_config(tmp_path, {"discountFloor": 200})
    hub = build_source_hub(config, fixture_path=FIXTURE)

    result = run_once(config, hub, dry_run=True, root=tmp_path, out=io.StringIO())

    # The RAM deal's $60 discount is now below the floor; the motherboard has
    # no parseable discount at all, which is not a floor failure.
    assert titles(result) == ["GIGABYTE B550 Eagle WIFI6 AM4 Motherboard"]


def test_discount_is_derived_from_listing_text_when_the_source_omits_it(tmp_path):
    fixture = tmp_path / "derived.json"
    fixture.write_text(
        json.dumps(
            [
                {
                    "source": "Reddit",
                    "id": "r-1",
                    "title": "[RAM] Corsair Vengeance LPX 32GB DDR4 was $200 now $120",
                    "price": 120.0,
                    "discount": None,
                    "url": "https://example.test/derived",
                }
            ]
        ),
        encoding="utf-8",
    )
    config = make_config(tmp_path)
    hub = build_source_hub(config, fixture_path=fixture)

    result = run_once(config, hub, dry_run=True, root=tmp_path, out=io.StringIO())

    assert result.matched[0].discount == 80


def test_dry_run_writes_price_floors_but_never_marks_items_seen(tmp_path):
    config = make_config(tmp_path)
    hub = build_source_hub(config, fixture_path=FIXTURE)

    run_once(config, hub, dry_run=True, root=tmp_path, out=io.StringIO())

    assert not (tmp_path / "seen.json").exists()
    assert not (tmp_path / "deals_log.csv").exists()
    floors = json.loads((tmp_path / "price-floors.json").read_text(encoding="utf-8"))
    assert floors == {"RAM:New": 120.0, "Motherboard:New": 139.99}
    history = json.loads((tmp_path / "price-history.json").read_text(encoding="utf-8"))
    assert [point["price"] for point in history["RAM:New"]] == [120.0]
    assert history["RAM:New"][0]["source"] == "Reddit"


def test_same_category_listings_get_distinct_item_series(tmp_path):
    fixture = tmp_path / "same-category.json"
    fixture.write_text(
        json.dumps(
            [
                {"source": "Reddit", "id": "ram-a", "title": "[RAM] Corsair Vengeance LPX 32GB (2x16GB) DDR4-3200", "price": 120, "url": "https://example.test/a"},
                {"source": "Reddit", "id": "ram-b", "title": "[RAM] Corsair Vengeance LPX 32GB (2x16GB) DDR4-3600", "price": 110, "url": "https://example.test/b"},
            ]
        ),
        encoding="utf-8",
    )
    config = make_config(tmp_path)
    result = run_once(config, build_source_hub(config, fixture_path=fixture), dry_run=True, root=tmp_path, out=io.StringIO())
    history = json.loads((tmp_path / "price-history.json").read_text(encoding="utf-8"))

    assert len(result.matched) == 2
    item_keys = [key for key, points in history.items() if key.count(":") >= 3 and not points[0].get("aggregate")]
    assert len(item_keys) == 2


def test_configured_cpu_identifier_merges_listing_ids_into_one_series(tmp_path):
    fixture = tmp_path / "same-cpu.json"
    fixture.write_text(
        json.dumps(
            [
                {"source": "Amazon", "id": "asin-a", "title": "AMD Ryzen 7 5800X3D CPU", "price": 350, "url": "https://example.test/a"},
                {"source": "eBay", "id": "listing-b", "title": "Ryzen 7 5800 X3D processor", "price": 320, "url": "https://example.test/b"},
            ]
        ),
        encoding="utf-8",
    )
    config = make_config(tmp_path)
    run_once(config, build_source_hub(config, fixture_path=fixture), dry_run=True, root=tmp_path, out=io.StringIO())
    history = json.loads((tmp_path / "price-history.json").read_text(encoding="utf-8"))

    assert len(history["CPU:New:item:ryzen-7-5800x3d"]) == 2


def test_real_run_logs_the_deal_marks_it_seen_and_notifies(tmp_path):
    config = make_config(tmp_path)
    hub = build_source_hub(config, fixture_path=FIXTURE)
    out = io.StringIO()

    result = run_once(config, hub, dry_run=False, root=tmp_path, out=out)

    with open(tmp_path / "deals_log.csv", newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == len(result.matched) == 2
    assert {row["Category"] for row in rows} == {"RAM", "Motherboard"}

    seen = set(json.loads((tmp_path / "seen.json").read_text(encoding="utf-8")))
    assert "Reddit:r-ram" in seen
    assert "Newegg:n-mb" in seen

    # The console notification carries the configured title and the deal line.
    text = out.getvalue()
    assert "PC Deal Watcher" in text
    assert "Corsair Vengeance LPX 32GB" in text
    assert "https://example.test/ram" in text


def test_a_second_run_does_not_re_notify_the_same_deals(tmp_path):
    config = make_config(tmp_path)
    hub = build_source_hub(config, fixture_path=FIXTURE)

    run_once(config, hub, dry_run=False, root=tmp_path, out=io.StringIO())
    second = run_once(config, hub, dry_run=False, root=tmp_path, out=io.StringIO())

    assert second.matched == []
    assert second.new_ids == []


def test_seen_listing_still_adds_a_new_price_observation(tmp_path):
    first_fixture = tmp_path / "first-price.json"
    second_fixture = tmp_path / "second-price.json"
    item = {
        "source": "Reddit",
        "id": "ram-tracked",
        "title": "[RAM] Corsair Vengeance LPX 32GB (2x16GB) DDR4-3200",
        "url": "https://example.test/tracked",
    }
    first_fixture.write_text(json.dumps([{**item, "price": 120}]), encoding="utf-8")
    second_fixture.write_text(json.dumps([{**item, "price": 105}]), encoding="utf-8")
    config = make_config(tmp_path)

    run_once(config, build_source_hub(config, fixture_path=first_fixture), dry_run=False, root=tmp_path, out=io.StringIO())
    second = run_once(config, build_source_hub(config, fixture_path=second_fixture), dry_run=False, root=tmp_path, out=io.StringIO())
    history = json.loads((tmp_path / "price-history.json").read_text(encoding="utf-8"))

    assert second.matched == []
    assert [point["price"] for point in history["RAM:New:Reddit:ram-tracked"]] == [120.0, 105.0]


def test_record_low_is_flagged_when_a_later_price_beats_the_floor(tmp_path):
    config = make_config(tmp_path)
    first = tmp_path / "first.json"
    first.write_text(
        json.dumps(
            [
                {
                    "source": "Reddit",
                    "id": "r-1",
                    "title": "[RAM] Corsair Vengeance LPX 32GB DDR4-3200",
                    "price": 120.0,
                    "discount": 60,
                    "url": "https://example.test/a",
                }
            ]
        ),
        encoding="utf-8",
    )
    cheaper = tmp_path / "cheaper.json"
    cheaper.write_text(
        json.dumps(
            [
                {
                    "source": "Reddit",
                    "id": "r-2",
                    "title": "[RAM] Corsair Vengeance LPX 32GB DDR4-3200",
                    "price": 99.0,
                    "discount": 60,
                    "url": "https://example.test/b",
                }
            ]
        ),
        encoding="utf-8",
    )

    run_once(config, build_source_hub(config, fixture_path=first), dry_run=True, root=tmp_path, out=io.StringIO())
    result = run_once(
        config, build_source_hub(config, fixture_path=cheaper), dry_run=True, root=tmp_path, out=io.StringIO()
    )

    assert result.matched[0].is_new_low is True


def test_a_source_with_no_adapter_is_logged_and_the_run_continues(tmp_path):
    config = make_config(
        tmp_path,
        {"sources": {"feeds": [{"name": "Reddit", "adapter": "missing"}], "retailers": []}},
    )
    hub = SourceHub()

    result = run_once(config, hub, dry_run=True, root=tmp_path, out=io.StringIO())

    assert result.matched == []
    assert "unknown adapter 'missing'" in (tmp_path / "errors.log").read_text(encoding="utf-8")


def test_cli_dry_run_uses_the_fixture_and_leaves_seen_alone(tmp_path, capsys):
    make_config(tmp_path)

    exit_code = main(
        ["--dry-run", "--config", str(tmp_path / "config.json"), "--defaults", str(EXAMPLE), "--fixture", str(FIXTURE)],
        root=tmp_path,
    )

    assert exit_code == 0
    assert "Corsair Vengeance LPX 32GB" in capsys.readouterr().out
    assert not (tmp_path / "seen.json").exists()


def test_cli_reports_a_missing_config_and_exits_non_zero(tmp_path):
    exit_code = main(["--dry-run", "--config", str(tmp_path / "nope.json"), "--defaults", str(EXAMPLE)], root=tmp_path)

    assert exit_code == 1
    assert "config file not found" in (tmp_path / "errors.log").read_text(encoding="utf-8")


def test_cli_reports_a_malformed_fixture_cleanly(tmp_path, capsys):
    make_config(tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(["not a deal object"]), encoding="utf-8")

    exit_code = main(
        ["--dry-run", "--config", str(tmp_path / "config.json"), "--defaults", str(EXAMPLE), "--fixture", str(bad)],
        root=tmp_path,
    )

    assert exit_code == 1
    assert "entry 0 must be a JSON object" in capsys.readouterr().err
