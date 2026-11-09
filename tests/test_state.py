"""State files and log output coverage."""

import csv
import json
from dataclasses import dataclass

from scraper.state import (
    add_seen_ids,
    get_price_floor,
    load_price_history,
    load_seen_ids,
    record_price_observation,
    seed_price_history_from_log,
    set_price_floor,
    write_deal_log,
    write_error_log,
    write_source_error,
)


@dataclass
class FakeDeal:
    source: str = "Newegg"
    category: str = "PSU"
    title: str = "Test PSU"
    price: float = 150.0
    price_with_tax: float = 161.61
    discount: float = 60.0
    price_per_unit: float | None = None
    url: str = "https://example.com"
    condition: str = "New"
    is_new_low: bool = True


def test_seen_ids_are_empty_when_the_file_does_not_exist(tmp_path):
    assert load_seen_ids(tmp_path / "seen.json") == set()


def test_seen_ids_round_trip(tmp_path):
    path = tmp_path / "seen.json"
    add_seen_ids(path, ["reddit:abc", "newegg:123"])
    assert load_seen_ids(path) == {"reddit:abc", "newegg:123"}


def test_seen_ids_merge_without_duplicates(tmp_path):
    path = tmp_path / "seen.json"
    add_seen_ids(path, ["reddit:abc"])
    add_seen_ids(path, ["reddit:abc", "woot:999"])
    assert json.loads(path.read_text(encoding="utf-8")) == ["reddit:abc", "woot:999"]


def test_seen_ids_recover_from_a_corrupt_file_and_log_it(tmp_path):
    path = tmp_path / "seen.json"
    path.write_text("{ this is not valid json ]]]", encoding="utf-8")
    error_log = tmp_path / "errors.log"

    assert load_seen_ids(path, error_log) == set()
    assert "Failed to parse seen.json" in error_log.read_text(encoding="utf-8")


def test_deal_log_creates_a_header_and_appends_rows(tmp_path):
    path = tmp_path / "deals.csv"
    write_deal_log(path, FakeDeal())
    write_deal_log(path, FakeDeal(title="Second PSU", price=99.0))

    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    assert len(rows) == 2
    assert list(rows[0]) == [
        "Timestamp",
        "Source",
        "Category",
        "Title",
        "Price",
        "PriceWithTax",
        "Discount",
        "PricePerUnit",
        "Url",
        "Condition",
        "IsNewLow",
    ]
    assert rows[0]["Source"] == "Newegg"
    assert rows[0]["Condition"] == "New"
    assert rows[0]["IsNewLow"] == "True"
    assert rows[1]["Title"] == "Second PSU"


def test_price_floor_is_none_before_it_is_set(tmp_path):
    path = tmp_path / "price-floors.json"
    assert get_price_floor(path, "GPU:New") is None
    set_price_floor(path, "PSU:New", 150)
    assert get_price_floor(path, "GPU:New") is None
    assert get_price_floor(path, "PSU:New") == 150


def test_price_floor_updates_in_place(tmp_path):
    path = tmp_path / "price-floors.json"
    set_price_floor(path, "RAM:New", 120)
    set_price_floor(path, "RAM:New", 99)
    assert get_price_floor(path, "RAM:New") == 99


def test_price_history_appends_and_keeps_the_latest_points(tmp_path):
    path = tmp_path / "price-history.json"
    for price in (120, 99, 105):
        record_price_observation(path, "RAM:New", price, "Newegg", "RAM listing", "https://example.com", max_points=2)

    history = load_price_history(path)

    assert [point["price"] for point in history["RAM:New"]] == [99.0, 105.0]
    assert history["RAM:New"][-1]["source"] == "Newegg"


def test_price_history_can_bootstrap_from_the_existing_deal_log(tmp_path):
    log = tmp_path / "deals.csv"
    log.write_text(
        "Timestamp,Source,Category,Title,Price,Condition,Url\n"
        "2026-01-01T00:00:00-05:00,Amazon,GPU,First GPU,650,New,https://example/1\n"
        "2026-01-02T00:00:00-05:00,Newegg,GPU,Second GPU,599,New,https://example/2\n",
        encoding="utf-8",
    )
    history = tmp_path / "price-history.json"

    seed_price_history_from_log(log, history, max_points=1)

    data = load_price_history(history)
    assert [point["price"] for point in data["GPU:New"]] == [599.0]


def test_error_log_writes_one_tab_separated_line(tmp_path):
    path = tmp_path / "errors.log"
    write_error_log(path, "State", "something broke")
    line = path.read_text(encoding="utf-8").strip()
    assert line.split("\t")[1:] == ["State", "something broke"]


def test_known_harmless_source_errors_are_downgraded(tmp_path):
    config = {
        "sources": {
            "silencedErrors": [
                {"source": "Woot", "pattern": "403|Forbidden", "message": "skipped (no API key configured)"}
            ]
        }
    }
    path = tmp_path / "errors.log"

    write_source_error(config, path, "Woot", "403 Forbidden for https://developer.woot.com/feed/Computers")
    write_source_error(config, path, "Newegg", "timed out after 30s")

    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert lines[0].endswith("Woot\tskipped (no API key configured)")
    assert lines[1].endswith("Newegg\ttimed out after 30s")
