"""Config overlay, category resolution, and validation.

Coverage for config loading, overlays, validation, and migration behavior.
"""

import json
from pathlib import Path

import pytest

from scraper.config import (
    ConfigError,
    deep_merge,
    load_config,
    repo_root,
    resolve_paths,
    resolved_category_map,
    validate_config,
)

EXAMPLE = repo_root() / "config.example.json"


def write(path: Path, data) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_deep_merge_overlays_scalar_leaves():
    merged = deep_merge({"taxRate": 0.07738, "discountFloor": 50}, {"discountFloor": 25})
    assert merged["discountFloor"] == 25
    assert merged["taxRate"] == 0.07738


def test_deep_merge_merges_nested_objects_key_by_key():
    merged = deep_merge({"priceCeilings": {"RAM": 150, "GPU": 650, "CPU": 400}}, {"priceCeilings": {"RAM": 99}})
    assert merged["priceCeilings"] == {"RAM": 99, "GPU": 650, "CPU": 400}


def test_deep_merge_adds_user_only_keys():
    assert deep_merge({"a": 1}, {"b": 2}) == {"a": 1, "b": 2}


def test_deep_merge_replaces_arrays_wholesale():
    merged = deep_merge({"feeds": ["Reddit", "Slickdeals", "Woot"]}, {"feeds": ["Slickdeals"]})
    assert merged["feeds"] == ["Slickdeals"]


def test_deep_merge_keeps_defaults_when_override_is_null():
    assert deep_merge({"a": 1}, None) == {"a": 1}
    assert deep_merge({"a": 1}, {"a": None}) == {"a": 1}


def test_old_flat_config_still_gets_every_new_key(tmp_path):
    user = write(
        tmp_path / "config.json",
        {"taxRate": 0.07738, "discountFloor": 50, "priceCeilings": {"RAM": 150, "GPU": 650, "CPU": 400}},
    )

    config = load_config(user, EXAMPLE)

    assert config["discountFloor"] == 50
    assert config["priceCeilings"]["GPU"] == 650
    assert config["configVersion"] == 2
    assert config["runtime"]["sourceTimeoutSec"] == 30
    assert config["runtime"]["priceHistoryMaxPoints"] == 500
    assert config["paths"]["seen"] == "seen.json"
    assert [feed["name"] for feed in config["sources"]["feeds"]] == ["Reddit", "Slickdeals", "Woot"]
    assert config["matching"]["mode"] == "pc"
    assert config["itemIdentifiers"][0]["id"] == "ryzen-7-5800x3d"


def test_partial_price_ceiling_override_keeps_the_others(tmp_path):
    user = write(tmp_path / "config.json", {"discountFloor": 50, "priceCeilings": {"RAM": 120}})

    config = load_config(user, EXAMPLE)

    assert config["priceCeilings"]["RAM"] == 120
    assert config["priceCeilings"]["CPU"] == 400


def test_pc_mode_resolves_the_configured_categories_and_alert_units(tmp_path):
    config = load_config(write(tmp_path / "config.json", {}), EXAMPLE)

    resolved = resolved_category_map(config)

    assert list(resolved) == ["RAM", "GPU", "CPU", "Motherboard", "Bundle"]
    assert resolved["RAM"] == {"query": "32gb ddr4 ram", "alertUnits": 32}
    assert resolved["GPU"]["alertUnits"] is None
    # The resolved map is what the runner searches, so in PC mode it must
    # carry the exact query table from config, not a hardcoded copy.
    assert [entry["query"] for entry in resolved.values()] == [
        "32gb ddr4 ram",
        "rtx 5060 ti",
        "ryzen 7 5800x3d",
        "am4 motherboard",
        "ryzen 5800x3d motherboard combo",
    ]


def test_generic_mode_resolves_the_rule_categories_and_their_searches(tmp_path):
    user = write(
        tmp_path / "config.json",
        {
            "matching": {
                "mode": "generic",
                "generic": {
                    "categories": {
                        "Airplane": {"query": "cessna 172 for sale", "includeAny": ["cessna 172"]},
                        "Glider": {"includeAny": ["dg-1000"]},
                    }
                },
            }
        },
    )

    config = load_config(user, EXAMPLE)
    resolved = resolved_category_map(config)

    assert list(resolved) == ["Airplane", "Glider"]
    assert resolved["Airplane"]["query"] == "cessna 172 for sale"
    # A generic category searches its own query when it has one, and falls
    # back to its own name when it doesn't.
    assert resolved["Glider"]["query"] == "Glider"
    # The PC category list stays untouched - the runner only reads the
    # resolved map, so an inactive mode never leaks into a run.
    assert list(config["categories"]) == ["RAM", "GPU", "CPU", "Motherboard", "Bundle"]


def test_missing_config_file_raises_instead_of_silently_defaulting(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "does-not-exist.json", EXAMPLE)


def test_malformed_config_file_raises(tmp_path):
    broken = tmp_path / "config.json"
    broken.write_text("{ this is not json ]]]", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid JSON"):
        load_config(broken, EXAMPLE)


def test_unknown_matching_mode_is_rejected(tmp_path):
    user = write(tmp_path / "config.json", {"matching": {"mode": "planes"}})
    with pytest.raises(ConfigError, match="matching.mode"):
        load_config(user, EXAMPLE)


def test_category_without_a_usable_query_is_rejected():
    config = {"categories": {"RAM": {"query": "   "}}, "matching": {"mode": "pc"}}
    with pytest.raises(ConfigError, match="no usable search query"):
        validate_config(config)


def test_generic_mode_with_no_rule_categories_is_rejected():
    config = {"matching": {"mode": "generic", "generic": {"categories": {}}}}
    with pytest.raises(ConfigError, match="no categories resolved"):
        validate_config(config)


def test_non_numeric_tax_rate_is_rejected(tmp_path):
    user = write(tmp_path / "config.json", {"taxRate": "seven percent"})
    with pytest.raises(ConfigError, match="taxRate"):
        load_config(user, EXAMPLE)


def test_non_positive_history_limit_is_rejected(tmp_path):
    user = write(tmp_path / "config.json", {"runtime": {"priceHistoryMaxPoints": 0}})
    with pytest.raises(ConfigError, match="priceHistoryMaxPoints"):
        load_config(user, EXAMPLE)


def test_invalid_item_identifier_rules_are_rejected(tmp_path):
    user = write(tmp_path / "config.json", {"itemIdentifiers": [{"category": "CPU"}]})

    with pytest.raises(ConfigError, match="itemIdentifiers"):
        load_config(user, EXAMPLE)


def test_resolve_paths_uses_the_configured_filenames():
    config = {
        "paths": {
            "seen": "s.json",
            "log": "l.csv",
            "errorLog": "e.log",
            "priceFloors": "p.json",
            "priceHistory": "h.json",
        }
    }
    paths = resolve_paths(config, root=Path("/tmp/example"))
    assert paths["seen"] == Path("/tmp/example/s.json")
    assert paths["error_log"] == Path("/tmp/example/e.log")
    assert paths["price_history"] == Path("/tmp/example/h.json")


def test_resolve_paths_honors_an_explicit_user_path(tmp_path):
    explicit = tmp_path / "state" / "history.json"
    paths = resolve_paths({"paths": {"priceHistory": str(explicit)}}, root=tmp_path / "checkout")
    assert paths["price_history"] == explicit


def test_runtime_has_no_machine_specific_absolute_paths():
    """The packaged runtime must work after the checkout is moved."""
    import re

    source_files = list((repo_root() / "scraper").glob("*.py")) + list((repo_root() / "scripts").glob("*.js"))
    source = "\n".join(path.read_text(encoding="utf-8") for path in source_files)
    # Avoid treating the ``s:/`` inside ``https://`` as a Windows drive.
    assert not re.search(r"(?<![A-Za-z])[A-Za-z]:[\\/]", source)
    assert not re.search(r"(?:\\\\Users\\\\|/Users/|/home/)", source)


def test_no_search_terms_or_telegram_references_are_hardcoded():
    """Config drives the searches. (The built-in PC matcher keeps fixed PC rules by design.)"""
    source = "\n".join(path.read_text(encoding="utf-8") for path in (repo_root() / "scraper").glob("*.py"))
    config = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    for category in config["categories"].values():
        assert category["query"] not in source
    # No Telegram integration of any kind: no client, no API endpoint, no
    # token/chat-id handling.
    lowered = source.lower()
    assert "import telegram" not in lowered
    assert "api.telegram.org" not in lowered
    assert "bot_token" not in lowered
    assert "chat_id" not in lowered
