"""Durable state and logs: seen ids, deal history, price floors, and errors.

Assumes a single writer (one run at a time) - read-modify-write here is not
atomic or crash-safe.
"""

from __future__ import annotations

import csv
import json
import os
import re
from datetime import datetime
from pathlib import Path

DEAL_LOG_COLUMNS = (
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
)


def timestamp() -> str:
    """Local ISO-8601 timestamp with offset."""
    return datetime.now().astimezone().isoformat()


def write_error_log(path, source: str, message: str) -> None:
    """Append one tab-separated ``timestamp / source / message`` line."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"{timestamp()}\t{source}\t{message}\n")


def _read_json_file(path, error_log_path, label):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        if error_log_path:
            write_error_log(error_log_path, "State", f"Failed to parse {label}: {exc}")
        return None


def load_seen_ids(path, error_log_path=None) -> set[str]:
    """The persisted ``Source:Id`` keys, or an empty set when unreadable."""
    data = _read_json_file(path, error_log_path, os.path.basename(str(path)))
    if not isinstance(data, list):
        return set()
    return {str(item) for item in data}


def add_seen_ids(path, ids) -> None:
    """Add ids to seen.json, preserving existing order and skipping duplicates."""
    path = Path(path)
    data = _read_json_file(path, None, path.name)
    ordered = [str(item) for item in data] if isinstance(data, list) else []
    known = set(ordered)
    for item in ids:
        item = str(item)
        if item not in known:
            ordered.append(item)
            known.add(item)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(ordered, handle, indent=2)


def write_deal_log(path, deal) -> None:
    """Append one matched deal to the CSV log, writing a header when new."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "Timestamp": timestamp(),
        "Source": deal.source,
        "Category": deal.category,
        "Title": deal.title,
        "Price": deal.price,
        "PriceWithTax": deal.price_with_tax,
        "Discount": deal.discount,
        "PricePerUnit": deal.price_per_unit,
        "Url": deal.url,
        "Condition": deal.condition,
        "IsNewLow": deal.is_new_low,
    }
    new_file = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(DEAL_LOG_COLUMNS))
        if new_file:
            writer.writeheader()
        writer.writerow(row)


def get_price_floor(path, key: str, error_log_path=None) -> float | None:
    """Lowest price seen for a ``Category:Condition`` key, or None."""
    data = _read_json_file(path, error_log_path, os.path.basename(str(path)))
    if not isinstance(data, dict):
        return None
    value = data.get(key)
    return None if value is None else float(value)


def set_price_floor(path, key: str, price: float) -> None:
    """Persist the lowest price seen for a ``Category:Condition`` key."""
    path = Path(path)
    data = _read_json_file(path, None, path.name)
    data = data if isinstance(data, dict) else {}
    data[key] = price
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)


def load_price_history(path, error_log_path=None) -> dict[str, list[dict]]:
    """Return recorded observations grouped by their persisted series key."""
    data = _read_json_file(path, error_log_path, os.path.basename(str(path)))
    if not isinstance(data, dict):
        return {}
    history = {}
    for key, observations in data.items():
        if not isinstance(observations, list):
            continue
        valid = [item for item in observations if isinstance(item, dict) and _number(item.get("price")) is not None]
        if valid:
            history[str(key)] = valid
    return history


def record_price_observation(
    path,
    key: str,
    price: float,
    source: str,
    title: str,
    url: str | None = None,
    max_points: int = 500,
    *,
    image: str | None = None,
    item_id: str | None = None,
    item_identifier: str | None = None,
    item_label: str | None = None,
    category: str | None = None,
    condition: str | None = None,
    aggregate: bool = False,
) -> None:
    """Append one observed price, keeping the history bounded and readable."""
    if price is None:
        return
    path = Path(path)
    history = load_price_history(path)
    observations = history.setdefault(key, [])
    observation = {
        "timestamp": timestamp(),
        "price": round(float(price), 2),
        "source": source,
        "title": title,
        "url": url,
        "image": image,
        "itemId": item_id,
        "itemIdentifier": item_identifier,
        "itemLabel": item_label,
        "category": category,
        "condition": condition,
    }
    if aggregate:
        observation["aggregate"] = True
    observations.append(observation)
    history[key] = observations[-max(1, int(max_points)) :]
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(history, handle, indent=2)


def seed_price_history_from_log(log_path, history_path, max_points: int = 500) -> None:
    """Build the first bounded history file from an existing deal CSV."""
    history_path = Path(history_path)
    if history_path.exists() or not Path(log_path).exists():
        return
    history = {}
    try:
        with open(log_path, newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                price = _number(row.get("Price"))
                category = row.get("Category")
                if price is None or not category:
                    continue
                condition = row.get("Condition") or "New"
                source = row.get("Source") or "Unknown"
                title = row.get("Title") or "Untitled listing"
                url = row.get("Url") or None
                stable = url or title
                item_key = f"{category}:{condition}:{source}:{stable}"
                observation = {
                    "timestamp": row.get("Timestamp"),
                    "price": round(price, 2),
                    "source": source,
                    "title": title,
                    "url": url,
                    "image": None,
                    "itemId": stable,
                    "category": category,
                    "condition": condition,
                }
                history.setdefault(item_key, []).append(observation)
                aggregate = dict(observation)
                aggregate["aggregate"] = True
                history.setdefault(f"{category}:{condition}", []).append(aggregate)
    except (OSError, csv.Error):
        return
    if not history:
        return
    history = {key: observations[-max(1, int(max_points)) :] for key, observations in history.items()}
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with open(history_path, "w", encoding="utf-8") as handle:
        json.dump(history, handle, indent=2)


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def write_source_error(config, error_log_path, source: str, message: str) -> None:
    """Log a source failure, downgrading known-harmless ones.

    ``sources.silencedErrors`` in config maps a source + message pattern to one
    clean line, so a source that fails the same way every poll (the shipped
    example: Woot with no API key) doesn't write an identical raw error every
    cycle forever.
    """
    for silenced in (config.get("sources") or {}).get("silencedErrors") or []:
        if not silenced:
            continue
        pattern = silenced.get("pattern")
        if source == silenced.get("source") and pattern and re.search(pattern, message, re.I):
            write_error_log(error_log_path, source, silenced.get("message") or message)
            return
    write_error_log(error_log_path, source, message)
