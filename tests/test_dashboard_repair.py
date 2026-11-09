"""Regression cases from saved retailer titles; never touch the user's history."""
import json

import pytest

from scraper.config import load_config, validate_config, ConfigError
from scraper.matching import canonical_item_identity, match_pc_title
from scraper.web import build_dashboard_data


def test_real_title_aliases_keep_variants_separate():
    rules = load_config()["itemIdentifiers"]
    identify = lambda title, cat="GPU": canonical_item_identity(title, cat, rules)
    a = identify("ASUS Dual GeForce RTX 5060 Ti 16GB GDDR7 OC Edition Graphics Card NVIDIA PCI 5.0")
    assert a == identify("NEW ASUS GeForce RTX 5060 Ti 16GB DDR7 Dual OC Edition Graphics Card")
    assert a != identify("ASUS Dual GeForce RTX 5060 Ti 16GB GDDR7 White OC Edition Graphics Card")
    assert identify("ASUS Dual RTX 5060 Ti 8GB OC") is None
    assert identify("ASUS Dual RTX 5060 Ti 16GB") is None
    assert identify("MSI Ventus GeForce RTX 5060 Ti 16GB with original receipt") is None
    board = identify("MSI - PRO B550M-VC WIFI (Socket AM4) AMD B550 MATX DDR4 Motherboard", "Motherboard")
    assert board == identify("MSI PRO PRO B550M-VC WIFI AM4 AMD B550 MATX AMD Motherboard", "Motherboard")
    assert board != identify("MSI PRO B550M PRO-VDH WIFI Motherboard", "Motherboard")
    assert identify("ASUS TUF GAMING B550M-PLUS WIFI II Motherboard", "Motherboard") is None


def test_grouped_history_preserves_provenance_and_own_floor(tmp_path):
    titles = ["ASUS Dual GeForce RTX 5060 Ti 16GB OC Graphics Card",
              "NEW ASUS GeForce RTX 5060 Ti 16GB DDR7 Dual OC Edition Graphics Card"]
    paths = {name: tmp_path / f"{name}.json" for name in ("price_history", "price_floors")}
    history = {f"GPU:{condition}:store:{i}": [{"title": title, "price": price,
        "source": source, "url": f"https://example.test/{i}", "condition": condition,
        "timestamp": f"2026-01-0{i + 1}T12:30:00Z"}]
        for i, (title, price, source, condition) in enumerate(zip(titles, [500, 400], ["A", "B"], ["New", "Used"]))}
    paths["price_history"].write_text(json.dumps(history))
    paths["price_floors"].write_text('{"GPU:New": 20, "GPU:Used": 10}')
    before = paths["price_history"].read_bytes()
    data = build_dashboard_data(paths, load_config()["itemIdentifiers"], True)
    assert len(data["summaries"]) == 1
    row = data["summaries"][0]
    assert row["floor"] == 400
    assert row["sources"] == ["A", "B"]
    assert row["conditions"] == ["New", "Used"]
    assert {p["url"] for p in data["history"][row["key"]]} == {"https://example.test/0", "https://example.test/1"}
    assert paths["price_history"].read_bytes() == before


def test_generic_mode_preserves_pc_named_categories_and_review_never_merges(tmp_path):
    paths = {name: tmp_path / f"{name}.json" for name in ("price_history", "price_floors")}
    titles = ["MSI Ventus RTX 5060 Ti 16GB Graphics Card Black", "MSI Ventus RTX 5060 Ti 16GB Graphics Card White", "Gaming PC"]
    paths["price_history"].write_text(json.dumps({f"GPU:New:shop:{i}": [{"title": t, "price": 500, "timestamp": "2026-01-01T12:30:00Z"}] for i, t in enumerate(titles)}))
    data = build_dashboard_data(paths)
    assert len(data["summaries"]) == 3
    assert any(w["kind"] == "review" and "not auto-merged" in w["message"] for w in data["warnings"])


def test_invalid_identity_pattern_fails_config_validation():
    config = load_config()
    config["itemIdentifiers"] = [{"category": "GPU", "id": "test", "includeAll": ["["]}]
    with pytest.raises(ConfigError, match="itemIdentifiers"):
        validate_config(config)


def test_motherboard_cpu_compatibility_is_not_a_cpu_or_bundle():
    title = "Motherboard Combo Fit for ASRock B550 Phantom Gaming-ITX/ax Motherboard Support Ryzen 5 5600X 5600G 5700x3D 5800x3D CPU DDR4 5400MHz"
    assert match_pc_title(title).category == "Motherboard"
    assert match_pc_title(title.replace("B550", "B450M")) is None
    assert match_pc_title("Ryzen 7 5800X3D CPU + MSI B550 Motherboard Bundle").category == "Bundle"
