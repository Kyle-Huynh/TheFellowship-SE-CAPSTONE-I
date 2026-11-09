"""Small local dashboard for item-level price history.

The dashboard deliberately stays dependency-free: Python serves JSON and one
HTML page, while the browser draws the interactive chart with SVG.
"""

from __future__ import annotations

import html
import json
import math
import re
import statistics
import sys
import webbrowser
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .matching import (
    canonical_item_identity,
    is_gpu_accessory_listing,
    is_whole_system_listing,
    match_pc_title,
)
from .state import load_price_history, timestamp


def _read_object(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8-sig") as handle:
            value = json.load(handle)
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _date(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _site(url: str | None) -> str | None:
    try:
        host = urlsplit(url or "").hostname or ""
    except ValueError:
        return None
    host = host.lower().removeprefix("www.")
    return host or None


def _favicon(url: str | None) -> str | None:
    host = _site(url)
    return f"https://{host}/favicon.ico" if host else None


def _media_url(value: str | None, page_url: str | None = None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    if value.startswith("//"):
        return f"https:{value}"
    if value.startswith("/"):
        parsed = urlsplit(page_url or "")
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}{value}"
    return value


def _title_identity(title: str) -> str | None:
    # ponytail: exact-title fallback; add a configured alias when retailers use different titles for one SKU.
    normalized = re.sub(r"[^a-z0-9]+", "", str(title).casefold())
    return f"title:{normalized}" if normalized else None


_PC_CATEGORIES = {"RAM", "GPU", "CPU", "PSU", "Motherboard", "Bundle"}


def _history_filter_reason(category: str, title: str) -> str:
    if category == "GPU" and is_gpu_accessory_listing(title):
        return "GPU power adapter/cable accessory"
    if category == "GPU" and re.search(r"\b5060\s*-?\s*ti\b", title, re.I) and not re.search(
        r"\b16\s*-?\s*gb\b", title, re.I
    ):
        return "RTX 5060 Ti is the non-target 8GB variant" if re.search(r"\b8\s*gb\b", title, re.I) else "RTX 5060 Ti capacity is unspecified (16GB required)"
    return "no longer matches the current PC category rules"


def _clean_history(history: dict, warning_events=None, validate_pc: bool = False) -> dict[str, list[dict]]:
    cleaned = {}
    warning_events = warning_events if warning_events is not None else []
    for key, observations in history.items():
        points = []
        running_low = math.inf
        for observation in observations:
            category = str(observation.get("category") or key.split(":", 1)[0])
            title = str(observation.get("title") or "")
            if validate_pc and category in _PC_CATEGORIES and is_whole_system_listing(title):
                warning_events.append(
                    {"kind": "filtered", "category": category, "reason": "whole-system listing", "title": title}
                )
                continue
            if validate_pc and category in _PC_CATEGORIES and title:
                match = match_pc_title(title)
                if not match or match.category != category:
                    warning_events.append(
                        {
                            "kind": "filtered",
                            "category": category,
                            "reason": _history_filter_reason(category, title),
                            "title": title,
                        }
                    )
                    continue
            if category in _PC_CATEGORIES and not title:
                continue
            try:
                price = float(observation.get("price"))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(price):
                continue
            point = dict(observation)
            point["price"] = round(price, 2)
            point["image"] = _media_url(point.get("image"), point.get("url"))
            point.setdefault("site", _site(point.get("url")))
            point.setdefault("logo", _favicon(point.get("url")))
            point["isRecordLow"] = price < running_low
            running_low = min(running_low, price)
            points.append(point)
        if points:
            cleaned[str(key)] = points
    return cleaned


def _duplicate_warning_events(history: dict[str, list[dict]], legacy_keys: set[str]) -> list[dict]:
    groups = {}
    for key, points in history.items():
        if key in legacy_keys or any(point.get("aggregate") for point in points):
            continue
        titles = {_title_identity(point.get("title") or "") for point in points}
        titles.discard(None)
        if len(titles) != 1:
            continue
        category = str(points[-1].get("category") or key.split(":", 1)[0])
        identity = next(iter(titles))
        group = groups.setdefault((category, identity), {"keys": set(), "titles": []})
        group["keys"].add(key)
        group["titles"].extend(str(point.get("title") or "") for point in points)
    events = []
    for (category, _), group in groups.items():
        if len(group["keys"]) < 2:
            continue
        examples = list(dict.fromkeys(title for title in group["titles"] if title))
        events.append(
            {
                "kind": "duplicate",
                "category": category,
                "count": len(group["keys"]),
                "title": examples[0] if examples else "Untitled listing",
                "examples": examples[:3],
            }
        )
    return events


def _rank_warnings(events: list[dict]) -> list[dict]:
    grouped = {}
    duplicate_events = []
    for event in events:
        if event.get("kind") == "duplicate":
            duplicate_events.append(dict(event))
            continue
        key = (event.get("category"), event.get("reason"))
        group = grouped.setdefault(key, {"kind": "filtered", "category": key[0], "reason": key[1], "count": 0, "titles": []})
        group["count"] += 1
        title = event.get("title")
        if title and title not in group["titles"]:
            group["titles"].append(title)

    warnings = []
    for group in grouped.values():
        count = group["count"]
        warnings.append(
            {
                "kind": "filtered",
                "category": group["category"],
                "count": count,
                "severity": "high" if count >= 5 else "medium" if count >= 2 else "low",
                "message": f"{count} stored {group['category']} observation(s) hidden: {group['reason']}.",
                "examples": group["titles"][:3],
            }
        )
    for event in duplicate_events:
        count = event["count"]
        warnings.append(
            {
                **event,
                "severity": "high" if count >= 5 else "medium",
                "message": f"{count} listing series share this title and were grouped into one item.",
            }
        )
    warnings.sort(key=lambda warning: (-int(warning.get("count") or 0), warning["kind"], warning.get("category") or ""))
    for rank, warning in enumerate(warnings, 1):
        warning["rank"] = rank
    return warnings


def _expand_legacy_history(history: dict[str, list[dict]]) -> tuple[dict[str, list[dict]], set[str]]:
    """Split pre-item history files that only used ``Category:Condition`` keys."""
    expanded = dict(history)
    legacy_keys = set()
    for key, points in history.items():
        parts = key.split(":", 1)
        if len(parts) != 2:
            continue
        has_aggregate = any(point.get("aggregate") for point in points)
        legacy_points = [point for point in points if not point.get("aggregate")]
        if not legacy_points or (not has_aggregate and any("itemId" in point for point in legacy_points)):
            continue
        groups = {}
        for point in legacy_points:
            stable = f"{point.get('source') or 'Unknown'}:{point.get('url') or point.get('title') or 'listing'}"
            groups.setdefault(stable, []).append(point)
        if len(groups) < 2 and not has_aggregate:
            continue
        legacy_keys.add(key)
        for stable, grouped in groups.items():
            item_key = f"{key}:{stable}"
            category, condition = parts
            running_low = math.inf
            item_points = []
            for point in grouped:
                item_point = {
                    **point,
                    "itemId": stable,
                    "category": category,
                    "condition": condition,
                    "isRecordLow": point["price"] < running_low,
                }
                running_low = min(running_low, point["price"])
                item_points.append(item_point)
            expanded[item_key] = item_points
    return expanded, legacy_keys


def _floor_key(key: str, point: dict) -> str:
    category = point.get("category")
    condition = point.get("condition")
    if category and condition:
        return f"{category}:{condition}"
    parts = key.split(":", 2)
    return ":".join(parts[:2]) if len(parts) >= 2 else key


def _series_category_condition(key: str, point: dict) -> tuple[str, str]:
    parts = key.split(":", 2)
    return (
        str(point.get("category") or (parts[0] if parts else "Uncategorized")),
        str(point.get("condition") or (parts[1] if len(parts) > 1 else "New")),
    )


def _merge_identified_history(history: dict[str, list[dict]], legacy_keys: set[str], identifiers) -> dict[str, list[dict]]:
    """Merge configured identities and exact repeated titles across listings."""
    identifiers = identifiers if isinstance(identifiers, list) else []
    groups = {}
    for key, points in history.items():
        if key in legacy_keys or any(point.get("aggregate") for point in points):
            continue
        # A category-only key is an intentional combined series from the old
        # writer; do not split it back into one row per title.
        if key.count(":") == 1 and any("itemId" in point for point in points) and not any(
            point.get("itemIdentifier") or point.get("itemLabel") for point in points
        ):
            continue
        category, condition = _series_category_condition(key, points[-1])
        identities = []
        for point in points:
            match = canonical_item_identity(point.get("title") or "", category, identifiers)
            identity = match[0] if match else point.get("itemIdentifier")
            label = match[1] if match else point.get("itemLabel")
            if not identity:
                identity = _title_identity(point.get("title") or "")
                label = point.get("title") or identity
            if not identity:
                identities = []
                break
            identities.append((str(identity), str(label or identity)))
        if not identities or len({identity for identity, _ in identities}) != 1:
            continue
        identity, label = identities[0]
        group = groups.setdefault(
            (category, identity),
            {"label": label, "points": [], "source_keys": set(), "conditions": set()},
        )
        group["points"].extend((point, condition) for point in points)
        group["source_keys"].add(key)
        group["conditions"].add(condition)

    if not groups:
        return history
    merged = dict(history)
    for (category, identity), group in groups.items():
        conditions = group["conditions"]
        condition = next(iter(conditions)) if len(conditions) == 1 else None
        canonical_key = (
            f"{category}:{condition}:item:{identity}" if condition else f"{category}:item:{identity}"
        )
        for source_key in group["source_keys"]:
            merged.pop(source_key, None)
        seen = set()
        points = []
        for point, point_condition in group["points"]:
            signature = tuple(point.get(name) for name in ("timestamp", "price", "source", "url", "title"))
            if signature in seen:
                continue
            seen.add(signature)
            points.append(
                {
                    **point,
                    "itemIdentifier": identity,
                    "itemLabel": group["label"],
                    "category": category,
                    "condition": point.get("condition") or point_condition,
                }
            )
        points.sort(key=lambda point: (_date(point.get("timestamp")).timestamp() if _date(point.get("timestamp")) else float("inf")))
        running_low = math.inf
        for point in points:
            point["isRecordLow"] = point["price"] < running_low
            running_low = min(running_low, point["price"])
        merged[canonical_key] = points
    return merged


def predict_next(points: list[dict]) -> dict | None:
    """Estimate the next observation with a linear trend and median cadence."""
    dated = []
    for point in points:
        when = _date(point.get("timestamp"))
        try:
            price = float(point.get("price"))
        except (TypeError, ValueError):
            continue
        if when is not None and math.isfinite(price):
            dated.append((when, price))
    if len(dated) < 2:
        return None
    dated.sort(key=lambda value: value[0])
    gaps = [(right[0] - left[0]).total_seconds() / 86400 for left, right in zip(dated, dated[1:])]
    gaps = [gap for gap in gaps if gap > 0]
    if not gaps:
        return None
    cadence = statistics.median(gaps)
    origin = dated[0][0]
    xs = [(when - origin).total_seconds() / 86400 for when, _ in dated]
    ys = [price for _, price in dated]
    x_mean = statistics.fmean(xs)
    y_mean = statistics.fmean(ys)
    denominator = sum((x - x_mean) ** 2 for x in xs)
    slope = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys)) / denominator if denominator else 0.0
    next_x = xs[-1] + cadence
    estimate = max(0.0, y_mean + slope * (next_x - x_mean))
    next_date = dated[-1][0] + timedelta(days=cadence)
    return {
        "date": next_date.isoformat(),
        "price": round(estimate, 2),
        "samples": len(dated),
        "cadenceDays": round(cadence, 2),
        "slopePerDay": round(slope, 4),
        "method": "linear trend + median observation cadence",
    }


def build_dashboard_data(paths: dict[str, Path], item_identifiers=None, validate_pc: bool = False) -> dict:
    """Build the JSON model consumed by the browser dashboard."""
    warning_events = []
    history, legacy_keys = _expand_legacy_history(
        _clean_history(load_price_history(paths["price_history"]), warning_events, validate_pc)
    )
    warning_events.extend(_duplicate_warning_events(history, legacy_keys))
    history = _merge_identified_history(history, legacy_keys, item_identifiers)
    floors = _read_object(paths["price_floors"])
    summaries = []
    for key, points in history.items():
        # Runner-created category aliases are kept for backwards-compatible
        # state inspection, but the UI shows one series per listing.
        if any(point.get("aggregate") for point in points) or key in legacy_keys:
            continue
        prices = [point["price"] for point in points]
        latest = points[-1]
        floor_key = _floor_key(key, latest)
        summaries.append(
            {
                "key": key,
                "itemId": latest.get("itemId"),
                "itemIdentifier": latest.get("itemIdentifier"),
                "category": latest.get("category") or key.split(":", 1)[0],
                "condition": latest.get("condition"),
                "title": latest.get("itemLabel") or latest.get("title") or key,
                "source": latest.get("source"),
                "site": latest.get("site") or _site(latest.get("url")),
                "logo": latest.get("logo") or _favicon(latest.get("url")),
                "url": latest.get("url"),
                "image": latest.get("image"),
                "count": len(points),
                "lowest": min(prices),
                "highest": max(prices),
                "latest": latest["price"],
                "floorKey": floor_key,
                "floor": min(prices),
                "sources": sorted({str(p.get("source") or "Unknown") for p in points}),
                "conditions": sorted({str(p.get("condition") or "New") for p in points}),
                "searchText": " ".join(str(p.get(field) or "") for p in points for field in ("title", "source", "site")),
                "recordCount": sum(1 for point in points if point["isRecordLow"]),
                "latestIsRecordLow": latest["isRecordLow"],
                "firstSeen": points[0].get("timestamp"),
                "lastSeen": latest.get("timestamp"),
                "prediction": predict_next(points),
            }
        )
    summaries.sort(
        key=lambda item: (
            str(item.get("category") or "Uncategorized").lower(),
            str(item.get("title") or "").lower(),
            item["key"].lower(),
        )
    )
    warnings = _rank_warnings(warning_events)
    # ponytail: quadratic review-only comparison for this small local catalog;
    # use model-token buckets if the catalog grows to thousands of products.
    candidates = []
    for index, left in enumerate(summaries):
        for right in summaries[index + 1:]:
            if left["category"] != right["category"]:
                continue
            if all(row.get("itemIdentifier") and not row["itemIdentifier"].startswith("title:") for row in (left, right)):
                continue  # Already assigned to two deliberately distinct products.
            a = re.sub(r"[^a-z0-9]+", " ", left["title"].lower()).strip()
            b = re.sub(r"[^a-z0-9]+", " ", right["title"].lower()).strip()
            brands = r"\b(?:asus|msi|gigabyte|asrock|pny|zotac|corsair|kingston|crucial|teamgroup)\b"
            brand_a, brand_b = re.search(brands, a), re.search(brands, b)
            if brand_a and brand_b and brand_a[0] != brand_b[0]:
                continue
            capacities = r"\b(\d+)\s*g(?:b)?\b"
            cap_a, cap_b = re.search(capacities, a), re.search(capacities, b)
            if cap_a and cap_b and cap_a[1] != cap_b[1]:
                continue
            if left["category"] == "RAM":
                # Explicit kit layout, speed, timings and part numbers override
                # superficial marketing-text similarity.
                ram_specs = r"\b(?:f4[ -][a-z0-9 -]+|cm[kw][a-z0-9]+)\b"
                sku_a, sku_b = re.search(ram_specs, a), re.search(ram_specs, b)
                if sku_a and sku_b and sku_a[0] != sku_b[0]:
                    continue
                specs = (r"\b(\d+)\s*x\s*(\d+)\s*gb", r"\b(\d{4})\s*(?:mhz|mt|\b)", r"\b(?:cl|c)(\d{2})\b")
                if any(re.findall(p, a) and re.findall(p, b) and re.findall(p, a) != re.findall(p, b) for p in specs):
                    continue
            family_a = family_b = None
            if left["category"] == "GPU":
                family_pattern = r"\b(?:ventus|shadow|prime|twin edge|amp|eagle|aero|windforce|gaming|dual(?! fan))\b"
                family_a, family_b = re.search(family_pattern, a), re.search(family_pattern, b)
                if family_a and family_b and family_a[0] != family_b[0]:
                    continue
            # An explicit different model code is not a useful duplicate hint.
            models = r"\b(?:b550[mi]?|x570s?|[45]\d{3})\b"
            if set(re.findall(models, a)) != set(re.findall(models, b)):
                continue
            if left["category"] == "Motherboard":
                families = r"\b(?:aorus (?:pro|elite)|ds3h|hdv|pro4|itx|gaming x|mortar|tomahawk|riptide|steel legend)\b"
                board_a, board_b = re.search(families, a), re.search(families, b)
                if board_a and board_b and board_a[0] != board_b[0]:
                    continue
            score = SequenceMatcher(None, a, b).ratio()
            same_gpu_family = brand_a and brand_b and family_a and family_b
            if score < .80 and not same_gpu_family:
                continue
            candidates.append({"kind": "review", "category": left["category"],
                "severity": "high" if score >= .9 else "medium", "score": round(score * 100),
                "message": f"{score:.0%} title similarity — possible duplicate or distinct variant; not auto-merged.",
                "examples": [left["title"], right["title"]], "keys": [left["key"], right["key"]]})
    warnings = sorted(candidates, key=lambda w: -w["score"]) + warnings
    for rank, warning in enumerate(warnings, 1):
        warning["rank"] = rank
    return {
        "generatedAt": timestamp(),
        "history": history,
        "floors": floors,
        "summaries": summaries,
        "warnings": warnings,
    }


def render_dashboard_html(title: str = "Deal price history") -> str:
    """Return the self-contained HTML shell; data is fetched from ``/api/prices``."""
    page = r'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>__TITLE__</title>
  <style>
    :root { color-scheme: dark; font-family: Inter, ui-sans-serif, system-ui, sans-serif; }
    * { box-sizing: border-box; }
    body { margin: 0; background: #070b12; color: #e8edf2; }
    main { max-width: 1180px; margin: 0 auto; padding: 26px 20px 52px; }
    header { display: flex; justify-content: space-between; gap: 16px; align-items: end; flex-wrap: wrap; }
    h1 { margin: 0 0 6px; font-size: 1.85rem; letter-spacing: -.03em; }
    h2 { margin: 0 0 12px; font-size: 1.1rem; }
    p { color: #96a5b8; margin: 0; }
    button, input, select { background: #111b29; color: inherit; border: 1px solid #31445b; border-radius: 6px; padding: 8px 10px; }
    input { min-width: 220px; }
    button { cursor: pointer; }
    button:hover { border-color: #70a8d8; }
    .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 24px 0; }
    .card, .panel { background: #0e1723; border: 1px solid #203147; border-radius: 10px; box-shadow: 0 12px 32px #0004; }
    .card { padding: 16px; }
    .card strong { display: block; font-size: 1.45rem; margin-top: 5px; }
    .panel { padding: 16px; margin-top: 16px; }
    .toolbar { display: flex; justify-content: space-between; gap: 12px; align-items: center; flex-wrap: wrap; }
    .toolbar > * { min-width: 0; max-width: 100%; }
    #search-form { display: flex; flex: 1 1 280px; min-width: 220px; gap: 6px; }
    #search-form input { min-width: 0; width: 100%; flex: 1; }
    #series { width: 320px; max-width: 100%; text-overflow: ellipsis; }
    .toolbar label { display: flex; align-items: center; gap: 8px; }
    #category-filter { max-width: 180px; }
    .chart-wrap { position: relative; }
    #chart { display: block; width: 100%; height: auto; aspect-ratio: 980 / 400; margin-top: 14px; background: #09111c; border-radius: 8px; }
    .chart-controls { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 10px; }
    button:disabled { opacity: .45; cursor: default; }
    .axis, .grid { stroke: #2a3b50; stroke-width: 1; }
    .grid { stroke-dasharray: 2 7; opacity: .75; }
    .series { fill: none; stroke-width: 3; filter: drop-shadow(0 0 4px currentColor); }
    .series.up { stroke: #35d07f; color: #35d07f; }
    .series.down { stroke: #ff6873; color: #ff6873; }
    .area { opacity: .12; stroke: none; }
    .area.up { fill: #35d07f; }
    .area.down { fill: #ff6873; }
    .point { fill: #f4c95d; stroke: #07101b; stroke-width: 2; cursor: crosshair; }
    .point.record { fill: #8ef0b0; }
    .selection-ring { fill: none; stroke: #f8fbff; stroke-width: 2; stroke-dasharray: 2 4; stroke-linecap: round; pointer-events: none; }
    .estimate { fill: #8fc7ff; stroke: #8fc7ff; stroke-dasharray: 4 4; }
    .floor { stroke: #e8a04b; stroke-dasharray: 7 5; pointer-events: none; }
    .tick, .label { fill: #91a2b5; font-size: 12px; pointer-events: none; }
    .tooltip { position: absolute; z-index: 2; display: none; width: 270px; padding: 10px; background: #101c2a; border: 1px solid #5a7695; border-radius: 8px; box-shadow: 0 12px 32px #0009; pointer-events: none; opacity: 1; transition: opacity .8s ease; }
    .tooltip.pinned { pointer-events: auto; }
    .tooltip.fade { opacity: 0; }
    .tooltip-head, .detail-head { display: flex; gap: 9px; align-items: center; }
    .tooltip img.product, .detail img.product { width: 54px; height: 54px; object-fit: contain; border-radius: 5px; background: #fff; }
    .tooltip img.logo, .detail img.logo { width: 23px; height: 23px; object-fit: contain; border-radius: 4px; background: #fff; }
    .tooltip strong, .detail strong { display: block; line-height: 1.25; }
    .tooltip small, .detail small { color: #9badc0; }
    .tooltip a, .detail a { color: #8fc7ff; }
    .detail { display: flex; gap: 14px; align-items: center; min-height: 72px; }
    .detail-copy { min-width: 0; flex: 1; }
    .detail-title { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .warning-list { margin: 12px 0 0; padding-left: 22px; max-height: 320px; overflow: auto; overflow-wrap: anywhere; }
    summary { cursor: pointer; }
    .warning-item { margin: 7px 0; }
    .warning-item.high { color: #ff9cae; }
    .warning-item.medium { color: #f8d27a; }
    .warning-item.low { color: #9fc7ef; }
    .warning-item small { display: block; color: #8092a7; margin-top: 2px; }
    table { width: 100%; border-collapse: collapse; margin-top: 10px; }
    th, td { text-align: left; padding: 9px 6px; border-bottom: 1px solid #203147; vertical-align: middle; }
    th { color: #96a5b8; font-size: .82rem; font-weight: 600; }
    td { font-variant-numeric: tabular-nums; }
    td.item { min-width: 260px; }
    .item-cell { display: flex; gap: 9px; align-items: center; }
    .item-cell > div { min-width: 0; }
    .item-cell button { overflow-wrap: anywhere; }
    .panel { min-width: 0; overflow-wrap: anywhere; }
    table { table-layout: fixed; }
    th:first-child { width: 38%; }
    .item-cell img { width: 34px; height: 34px; object-fit: contain; border-radius: 4px; background: #fff; }
    .item-cell button { border: 0; padding: 0; background: transparent; text-align: left; color: #e8edf2; }
    .item-cell button:hover { color: #8fc7ff; }
    .category-row th { padding-top: 18px; color: #8fc7ff; letter-spacing: .08em; text-transform: uppercase; }
    .muted { color: #8092a7; }
    .error { color: #ff9cae; margin-top: 14px; }
    @media (max-width: 800px) { .toolbar { align-items: stretch; } .toolbar label { flex: 1 1 100%; display: grid; grid-template-columns: 70px minmax(0, 1fr); } #series { width: 100%; min-width: 0; } #search-form { flex-basis: 100%; } th:nth-child(n+4), td:nth-child(n+4) { display: none; } td.item { min-width: 0; } th:first-child { width: 50%; } .cards { grid-template-columns: repeat(2, minmax(0, 1fr)); } .card strong { font-size: 1.1rem; } }
  </style>
</head>
<body>
<main>
  <header>
    <div><h1>__TITLE__</h1><p>Organized item series with ranked data warnings. Click a point to pin its details and open the listing link.</p></div>
    <button id="refresh" type="button">Refresh</button>
  </header>
  <section class="cards" aria-label="History summary">
    <div class="card"><span class="muted">Tracked items</span><strong id="series-count">-</strong></div>
    <div class="card"><span class="muted">Observations</span><strong id="observation-count">-</strong></div>
    <div class="card"><span class="muted">Lowest recorded</span><strong id="lowest-price">-</strong></div>
    <div class="card"><span class="muted">Updated</span><strong id="updated-at">-</strong></div>
  </section>
  <section class="panel">
    <div class="toolbar">
      <form id="search-form" role="search"><input id="search" type="search" placeholder="Search item, source, or site" aria-label="Search tracked items"><button type="submit">Search</button></form>
      <label for="category-filter">Category <select id="category-filter"><option value="">All categories</option></select></label>
      <label for="series">Item <select id="series"></select></label>
      <span id="status" class="muted"></span>
    </div>
    <div class="chart-wrap">
      <svg id="chart" viewBox="0 0 980 400" role="img" aria-label="Stock-style item price history chart"></svg>
      <div id="tooltip" class="tooltip" role="status"></div>
    </div>
    <div class="chart-controls"><button id="zoom-in" type="button" aria-label="Zoom in">+</button><button id="zoom-out" type="button" aria-label="Zoom out">−</button><button id="zoom-reset" type="button">Reset zoom</button><span id="zoom-status" class="muted">Scroll over the chart to zoom the time window.</span></div>
  </section>
  <section id="warnings-panel" class="panel" hidden>
    <details><summary id="warning-summary">Data review</summary><p>Similarity is a review hint, not proof of a duplicate. Edit itemIdentifiers in your config to resolve known aliases.</p><ol id="warning-list" class="warning-list"></ol></details>
  </section>
  <section class="panel">
    <h2>Selected item</h2><div id="item-detail" class="detail"><span class="muted">Select an item to see its image and source.</span></div>
  </section>
  <section class="panel">
    <h2>Tracked items</h2>
    <table><thead><tr><th>Item / source</th><th>Samples</th><th>Low → high</th><th>Latest</th><th>Next estimate</th><th>Last seen</th></tr></thead><tbody id="summary-body"></tbody></table>
  </section>
  <p id="error" class="error" role="alert"></p>
</main>
<script>
const state = { data: null, selected: null, query: '', category: '', chartKey: null, selectedPoint: null, pinned: false, tooltipTimer: null, fadeTimer: null, zoom: 1, zoomCenter: .5 };
const money = value => value == null ? '-' : '$' + Number(value).toFixed(2);
const text = (id, value) => document.getElementById(id).textContent = value;
const shortDate = value => value ? new Date(value).toLocaleString() : '-';
const dateOnly = value => value ? new Date(value).toLocaleDateString() : '-';
const dateTime = value => value ? new Date(value).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '-';
const clip = (value, limit = 120) => { const text = String(value || ''); return text.length > limit ? `${text.slice(0, limit - 1)}…` : text; };
const el = (tag, value, className) => { const node = document.createElement(tag); if (value != null) node.textContent = value; if (className) node.className = className; return node; };

function svgElement(name, attrs) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', name);
  Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, value));
  return node;
}

function addImage(parent, src, className, alt) {
  if (!src) return;
  const image = document.createElement('img'); image.src = src; image.alt = alt || ''; image.loading = 'lazy'; image.className = className;
  image.onerror = () => image.remove(); parent.appendChild(image);
}

function clearTooltipTimers() {
  clearTimeout(state.tooltipTimer); clearTimeout(state.fadeTimer);
  state.tooltipTimer = null; state.fadeTimer = null;
}

function showTooltip(point, event, pinned = false) {
  const tooltip = document.getElementById('tooltip');
  clearTooltipTimers(); state.pinned = pinned; tooltip.classList.remove('fade'); tooltip.classList.toggle('pinned', pinned);
  tooltip.replaceChildren();
  const head = el('div', null, 'tooltip-head');
  addImage(head, point.image, 'product', point.title || 'Product image'); addImage(head, point.logo, 'logo', `${point.site || point.source || 'Source'} logo`);
  const copy = el('div'); copy.appendChild(el('strong', money(point.price))); copy.appendChild(el('small', `${shortDate(point.timestamp)} · ${point.source || 'Unknown source'} · ${point.condition || 'Condition unknown'}`));
  head.appendChild(copy); tooltip.appendChild(head);
  const site = point.site || 'site unavailable'; tooltip.appendChild(el('div', `${point.title || 'Untitled listing'} · ${site}`));
  const link = document.createElement('a'); link.textContent = point.url ? 'Open listing' : 'No listing URL'; link.href = point.url || '#'; link.target = '_blank'; link.rel = 'noopener'; if (!point.url) link.removeAttribute('href'); tooltip.appendChild(link);
  const wrap = document.querySelector('.chart-wrap').getBoundingClientRect();
  const left = Math.min(Math.max(event.clientX - wrap.left + 14, 8), Math.max(8, wrap.width - 286));
  const top = Math.min(Math.max(event.clientY - wrap.top + 14, 8), Math.max(8, wrap.height - 132));
  tooltip.style.left = `${left}px`; tooltip.style.top = `${top}px`; tooltip.style.display = 'block';
  if (pinned) {
    state.tooltipTimer = setTimeout(() => {
      tooltip.classList.add('fade');
      state.fadeTimer = setTimeout(() => { tooltip.style.display = 'none'; tooltip.classList.remove('fade', 'pinned'); state.pinned = false; }, 800);
    }, 5000);
  }
}

function hideTooltip(immediate = false) {
  if (state.pinned && !immediate) return;
  const tooltip = document.getElementById('tooltip'); clearTooltipTimers(); state.pinned = false;
  if (immediate) { tooltip.style.display = 'none'; tooltip.classList.remove('fade', 'pinned'); return; }
  tooltip.classList.add('fade'); state.fadeTimer = setTimeout(() => { tooltip.style.display = 'none'; tooltip.classList.remove('fade'); }, 800);
}

function pinTooltip(point, event) {
  state.selectedPoint = { key: state.chartKey, timestamp: point.timestamp || point.date, price: Number(point.price) };
  const position = { clientX: event.clientX, clientY: event.clientY };
  drawChart(state.chartKey); showTooltip(point, position, true);
}

function isSelectedPoint(point) {
  if (!state.selectedPoint || state.selectedPoint.key !== state.chartKey) return false;
  return state.selectedPoint.timestamp === (point.timestamp || point.date) && state.selectedPoint.price === Number(point.price);
}

function drawChart(key) {
  const svg = document.getElementById('chart');
  const previousKey = state.chartKey;
  state.chartKey = key;
  if (previousKey !== key) { state.zoom = 1; state.zoomCenter = .5; }
  if (state.selectedPoint && state.selectedPoint.key !== key) state.selectedPoint = null;
  hideTooltip(true);
  while (svg.firstChild) svg.removeChild(svg.firstChild);
  const points = state.data.history[key] || [];
  const summary = state.data.summaries.find(row => row.key === key);
  state.timeBounds = null;
  ['zoom-in', 'zoom-out', 'zoom-reset'].forEach(id => document.getElementById(id).disabled = true);
  text('zoom-status', 'No dated observations to zoom.');
  if (!points.length || !summary) return;
  const width = Math.max(300, Math.min(980, svg.clientWidth)), height = 400, pad = 58;
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`); svg.style.aspectRatio = `${width} / ${height}`;
  const prediction = summary.prediction ? { ...summary.prediction, predicted: true, source: summary.source, title: summary.title, image: summary.image, site: summary.site, url: summary.url } : null;
  const allPlotted = prediction ? points.concat(prediction) : points;
  const times = allPlotted.map(point => Date.parse(point.date || point.timestamp)).filter(Number.isFinite);
  const fullMinTime = Math.min(...times), fullMaxTime = Math.max(...times);
  const hasDateScale = times.length > 1 && Number.isFinite(fullMinTime) && fullMaxTime > fullMinTime;
  let minTime = fullMinTime, maxTime = fullMaxTime;
  if (hasDateScale && state.zoom > 1) {
    const fullSpan = fullMaxTime - fullMinTime, visibleSpan = fullSpan / state.zoom;
    const center = fullMinTime + fullSpan * state.zoomCenter;
    minTime = Math.max(fullMinTime, Math.min(center - visibleSpan / 2, fullMaxTime - visibleSpan));
    maxTime = minTime + visibleSpan;
  }
  if (hasDateScale) {
    state.timeBounds = { fullMinTime, fullMaxTime, minTime, maxTime };
    document.getElementById('zoom-in').disabled = state.zoom >= 12;
    document.getElementById('zoom-out').disabled = state.zoom <= 1;
    document.getElementById('zoom-reset').disabled = state.zoom <= 1;
  }
  const dateScale = hasDateScale && maxTime > minTime;
  const visible = point => {
    const time = Date.parse(point.date || point.timestamp);
    return !dateScale || !Number.isFinite(time) || (time >= minTime && time <= maxTime);
  };
  // Keep neighbors so zooming between sparse observations still draws context.
  const datedPoints = points.filter(p => Number.isFinite(Date.parse(p.timestamp))).sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
  const before = datedPoints.filter(p => Date.parse(p.timestamp) < minTime).at(-1);
  const after = datedPoints.find(p => Date.parse(p.timestamp) > maxTime);
  const chartPoints = dateScale ? datedPoints.filter(p => visible(p) || p === before || p === after) : points;
  const chartPrediction = prediction && visible(prediction) ? prediction : null;
  const plotted = chartPrediction ? chartPoints.concat(chartPrediction) : chartPoints;
  if (!chartPoints.length) return;
  const x = (point, index) => dateScale && Number.isFinite(Date.parse(point.date || point.timestamp))
    ? pad + ((Date.parse(point.date || point.timestamp) - minTime) / (maxTime - minTime)) * (width - pad * 2)
    : pad + (index / Math.max(plotted.length - 1, 1)) * (width - pad * 2);
  const values = plotted.map(point => Number(point.price)).filter(Number.isFinite);
  const floor = Number(summary.lowest);
  const low = Math.min(...values, Number.isFinite(floor) ? floor : Infinity);
  const high = Math.max(...values, Number.isFinite(floor) ? floor : -Infinity);
  const spread = Math.max(high - low, Math.max(high * .04, 1));
  const y = value => height - pad - ((value - low) / spread) * (height - pad * 2);
  for (let step = 0; step <= 4; step++) {
    const value = low + spread * (step / 4), yy = y(value);
    svg.appendChild(svgElement('line', { x1: pad, y1: yy, x2: width - pad, y2: yy, class: 'grid' }));
    const label = svgElement('text', { x: 8, y: yy + 4, class: 'label' }); label.textContent = money(value); svg.appendChild(label);
  }
  svg.appendChild(svgElement('line', { x1: pad, y1: pad, x2: pad, y2: height - pad, class: 'axis' }));
  svg.appendChild(svgElement('line', { x1: pad, y1: height - pad, x2: width - pad, y2: height - pad, class: 'axis' }));
  const defs = svgElement('defs', {}), clipPath = svgElement('clipPath', { id: 'plot-clip' });
  clipPath.appendChild(svgElement('rect', { x: pad - 12, y: pad - 12, width: width - 2 * pad + 24, height: height - 2 * pad + 24 }));
  defs.appendChild(clipPath); svg.appendChild(defs);
  const marks = svgElement('g', { 'clip-path': 'url(#plot-clip)' }); svg.appendChild(marks);
  const actualCoords = chartPoints.map((point, index) => `${x(point, index)},${y(Number(point.price))}`);
  const direction = Number(chartPoints.at(-1).price) >= Number(chartPoints[0].price) ? 'up' : 'down';
  if (actualCoords.length > 1) {
    const area = `${actualCoords.join(' ')} ${x(chartPoints.at(-1), chartPoints.length - 1)},${height - pad} ${x(chartPoints[0], 0)},${height - pad}`;
    marks.appendChild(svgElement('polygon', { points: area, class: `area ${direction}` }));
    marks.appendChild(svgElement('polyline', { points: actualCoords.join(' '), class: `series ${direction}` }));
  }
  chartPoints.forEach((point, index) => {
    if (!visible(point)) return;
    if (isSelectedPoint(point)) marks.appendChild(svgElement('circle', { cx: x(point, index), cy: y(Number(point.price)), r: 12, class: 'selection-ring' }));
    const circle = svgElement('circle', { cx: x(point, index), cy: y(Number(point.price)), r: 6, class: point.isRecordLow ? 'point record' : 'point' });
    circle.addEventListener('mouseenter', event => { if (!state.pinned) showTooltip(point, event); }); circle.addEventListener('mousemove', event => { if (!state.pinned) showTooltip(point, event); }); circle.addEventListener('mouseleave', () => hideTooltip()); circle.addEventListener('click', event => pinTooltip(point, event)); marks.appendChild(circle);
  });
  if (chartPrediction) {
    const last = datedPoints.at(-1) || points.at(-1);
    marks.appendChild(svgElement('line', { x1: x(last, chartPoints.length - 1), y1: y(Number(last.price)), x2: x(chartPrediction, plotted.length - 1), y2: y(Number(chartPrediction.price)), class: 'estimate' }));
    const px = x(chartPrediction, plotted.length - 1), py = y(Number(chartPrediction.price));
    if (isSelectedPoint(chartPrediction)) svg.appendChild(svgElement('circle', { cx: px, cy: py, r: 12, class: 'selection-ring' }));
    const marker = svgElement('rect', { x: px - 5, y: py - 5, width: 10, height: 10, transform: `rotate(45 ${px} ${py})`, class: 'estimate' });
    const estimatedPoint = { ...chartPrediction, title: `${chartPrediction.title || summary.title} (estimate)`, timestamp: chartPrediction.date };
    marker.addEventListener('mouseenter', event => { if (!state.pinned) showTooltip(estimatedPoint, event); }); marker.addEventListener('mouseleave', () => hideTooltip()); marker.addEventListener('click', event => pinTooltip(estimatedPoint, event)); svg.appendChild(marker);
  }
  if (Number.isFinite(floor)) {
    svg.appendChild(svgElement('line', { x1: pad, y1: y(floor), x2: width - pad, y2: y(floor), class: 'floor' }));
    const label = svgElement('text', { x: width - pad - 4, y: y(floor) - 7, 'text-anchor': 'end', class: 'label' }); label.textContent = `record floor ${money(floor)}`; svg.appendChild(label);
  }
  const tickTimes = dateScale ? (width < 550 ? [minTime, maxTime] : [minTime, (minTime + maxTime) / 2, maxTime]) : [times[0]];
  tickTimes.forEach((time, index) => {
    const xx = pad + index / Math.max(1, tickTimes.length - 1) * (width - pad * 2);
    const tick = svgElement('text', { x: xx, y: height - 28, 'text-anchor': index === 0 ? 'start' : index === tickTimes.length - 1 ? 'end' : 'middle', class: 'tick' });
    if (width < 550 && Number.isFinite(time)) {
      tick.textContent = new Date(time).toLocaleDateString([], { month: 'short', day: 'numeric' });
      const clock = svgElement('tspan', { x: xx, dy: 16 }); clock.textContent = new Date(time).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }); tick.appendChild(clock);
    } else tick.textContent = Number.isFinite(time) ? dateTime(time) : 'Time unavailable';
    svg.appendChild(tick);
  });
  text('zoom-status', dateScale ? `Zoom ${state.zoom.toFixed(2)}× · ${shortDate(minTime)} → ${shortDate(maxTime)} (local time)` : 'Only one recorded time — zoom available after more observations.');
}

function changeZoom(factor, fraction = .5) {
  if (!state.timeBounds) return;
  const { fullMinTime, fullMaxTime, minTime, maxTime } = state.timeBounds;
  const zoom = Math.min(12, Math.max(1, state.zoom * factor));
  const span = (fullMaxTime - fullMinTime) / zoom;
  const anchor = minTime + fraction * (maxTime - minTime);
  const start = Math.max(fullMinTime, Math.min(anchor - fraction * span, fullMaxTime - span));
  state.zoom = zoom;
  state.zoomCenter = (start + span / 2 - fullMinTime) / (fullMaxTime - fullMinTime);
  drawChart(state.chartKey);
}

function zoomChart(event) {
  if (!state.timeBounds || !event.deltaY) return;
  // Transform screen coordinates into the SVG viewBox (including letterboxing).
  const matrix = event.currentTarget.getScreenCTM();
  if (!matrix) return;
  const pointer = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
  const plotWidth = event.currentTarget.viewBox.baseVal.width - 116;
  if (pointer.x < 58 || pointer.x > plotWidth + 58 || pointer.y < 58 || pointer.y > 342) return;
  event.preventDefault();
  changeZoom(event.deltaY < 0 ? 1.25 : .8, (pointer.x - 58) / plotWidth);
}

function renderDetail(row) {
  const detail = document.getElementById('item-detail'); detail.replaceChildren();
  if (!row) { detail.appendChild(el('span', 'Select an item to see its image and source.', 'muted')); return; }
  addImage(detail, row.image, 'product', row.title);
  const copy = el('div', null, 'detail-copy'); const head = el('div', null, 'detail-head'); addImage(head, row.logo, 'logo', `${row.site || row.source || 'Source'} logo`); head.appendChild(el('strong', (row.sources || [row.source || 'Unknown source']).join(', '))); copy.appendChild(head); copy.appendChild(el('strong', row.title, 'detail-title')); copy.appendChild(el('small', `${(row.conditions || []).join(' / ')} · ${row.count} observations · last seen ${shortDate(row.lastSeen)}`));
  if (row.url) { const link = document.createElement('a'); link.href = row.url; link.target = '_blank'; link.rel = 'noopener'; link.textContent = `Open latest listing (${row.source || row.site || 'source'})`; copy.appendChild(link); }
  detail.appendChild(copy);
}

function matchesFilter(row) {
  const haystack = [row.title, row.searchText, row.source, row.site, row.category, row.condition].filter(Boolean).join(' ').toLowerCase();
  return (!state.query || haystack.includes(state.query)) && (!state.category || row.category === state.category);
}

function renderWarnings(warnings) {
  const panel = document.getElementById('warnings-panel');
  const list = document.getElementById('warning-list');
  list.replaceChildren();
  const entries = warnings || [];
  text('warning-summary', `Data review · ${entries.filter(w => w.kind === 'review').length} possible duplicate pairs · ${entries.filter(w => w.kind !== 'review').length} cleanup notices`);
  panel.hidden = !entries.length;
  entries.forEach(warning => {
    const item = el('li', null, `warning-item ${warning.severity || 'medium'}`);
    item.appendChild(el('strong', `#${warning.rank} ${warning.category || 'Data'} · ${warning.kind === 'review' ? 'Review' : warning.kind === 'duplicate' ? 'Grouped' : 'Filtered'}: `));
    item.appendChild(document.createTextNode(warning.message || 'Review this stored item.'));
    if (warning.examples && warning.examples.length) item.appendChild(el('small', `Examples: ${warning.examples.map(title => clip(title)).join(' | ')}`));
    list.appendChild(item);
  });
}

function render(data) {
  state.data = data;
  renderWarnings(data.warnings);
  const allRows = data.summaries;
  const categoryFilter = document.getElementById('category-filter');
  const categories = [...new Set(allRows.map(row => row.category || 'Uncategorized'))].sort((a, b) => a.localeCompare(b));
  categoryFilter.replaceChildren(el('option', 'All categories'));
  categoryFilter.options[0].value = '';
  categories.forEach(category => { const option = el('option', category); option.value = category; categoryFilter.appendChild(option); });
  categoryFilter.value = categories.includes(state.category) ? state.category : '';
  state.category = categoryFilter.value;
  const summaries = allRows.filter(matchesFilter), allPoints = summaries.flatMap(row => data.history[row.key] || []);
  text('series-count', summaries.length); text('observation-count', allPoints.length); text('lowest-price', allPoints.length ? money(Math.min(...allPoints.map(point => Number(point.price)))) : '-'); text('updated-at', shortDate(data.generatedAt));
  const select = document.getElementById('series'), previous = state.selected; select.replaceChildren();
  const groups = new Map(); summaries.forEach(row => { const category = row.category || 'Uncategorized'; if (!groups.has(category)) groups.set(category, []); groups.get(category).push(row); });
  groups.forEach((rows, category) => { const group = document.createElement('optgroup'); group.label = category; rows.forEach(row => { const option = document.createElement('option'); option.value = row.key; option.textContent = clip(row.title || row.key, 44); option.title = row.title || row.key; group.appendChild(option); }); select.appendChild(group); });
  state.selected = summaries.some(row => row.key === previous) ? previous : (summaries[0] || {}).key; select.value = state.selected || '';
  select.onchange = () => { state.selected = select.value; drawChart(state.selected); renderDetail(summaries.find(row => row.key === state.selected)); };
  drawChart(state.selected); renderDetail(summaries.find(row => row.key === state.selected));
  const body = document.getElementById('summary-body'); body.replaceChildren(); let lastCategory = null;
  summaries.forEach(row => {
    const category = row.category || 'Uncategorized';
    if (category !== lastCategory) { const heading = document.createElement('tr'); heading.className = 'category-row'; const cell = document.createElement('th'); cell.colSpan = 6; cell.textContent = category; heading.appendChild(cell); body.appendChild(heading); lastCategory = category; }
    const tr = document.createElement('tr'); tr.addEventListener('click', () => { state.selected = row.key; select.value = row.key; drawChart(row.key); renderDetail(row); });
    const item = el('td', null, 'item'); const itemCell = el('div', null, 'item-cell'); addImage(itemCell, row.image, '', row.title); const copy = el('div'); const button = el('button', row.title); button.type = 'button'; copy.appendChild(button); copy.appendChild(el('small', `${row.source || 'Unknown'} · ${row.site || 'site unavailable'}`, 'muted')); itemCell.appendChild(copy); item.appendChild(itemCell); tr.appendChild(item);
    [row.count, `${money(row.lowest)} → ${money(row.highest)}`, `${row.latestIsRecordLow ? '★ ' : ''}${money(row.latest)}`, row.prediction ? `${dateOnly(row.prediction.date)} · ${money(row.prediction.price)}` : 'Not enough data', shortDate(row.lastSeen)].forEach(value => tr.appendChild(el('td', value, value === 'Not enough data' ? 'muted' : '')));
    body.appendChild(tr);
  });
  text('status', summaries.length ? `Showing ${summaries.length} of ${allRows.length} items · auto-refreshes every 30 seconds` : 'No matching items');
}

async function load() {
  try { const response = await fetch('/api/prices', { cache: 'no-store' }); if (!response.ok) throw new Error(`HTTP ${response.status}`); document.getElementById('error').textContent = ''; render(await response.json()); }
  catch (error) { document.getElementById('error').textContent = `Could not load price history: ${error.message}`; }
}
document.getElementById('search-form').addEventListener('submit', event => { event.preventDefault(); state.query = document.getElementById('search').value.trim().toLowerCase(); if (state.data) render(state.data); });
document.getElementById('category-filter').addEventListener('change', event => { state.category = event.target.value; if (state.data) render(state.data); });
document.getElementById('chart').addEventListener('wheel', zoomChart, { passive: false });
document.getElementById('zoom-in').onclick = () => changeZoom(1.25);
document.getElementById('zoom-out').onclick = () => changeZoom(.8);
document.getElementById('zoom-reset').onclick = () => { state.zoom = 1; state.zoomCenter = .5; drawChart(state.chartKey); };
window.addEventListener('resize', () => { if (state.data) drawChart(state.chartKey); });
document.getElementById('refresh').onclick = load; load(); setInterval(load, 30000);
</script>
</body>
</html>'''
    return page.replace("__TITLE__", html.escape(title, quote=True))


def _handler(paths: dict[str, Path], title: str, item_identifiers=None, validate_pc: bool = False):
    class DashboardHandler(BaseHTTPRequestHandler):
        def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802 - http.server API name
            route = urlsplit(self.path).path
            if route == "/":
                self._send(render_dashboard_html(title).encode("utf-8"), "text/html; charset=utf-8")
                return
            if route == "/api/prices":
                payload = json.dumps(
                    build_dashboard_data(paths, item_identifiers, validate_pc), ensure_ascii=False
                ).encode("utf-8")
                self._send(payload, "application/json; charset=utf-8")
                return
            self._send(b"Not found", "text/plain; charset=utf-8", 404)

        def log_message(self, format, *args):  # noqa: A002 - http.server API name
            return

    return DashboardHandler


def serve_dashboard(
    paths: dict[str, Path],
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = False,
    item_identifiers=None,
    validate_pc: bool = False,
) -> int:
    """Serve the dashboard until Ctrl+C, returning a normal CLI status code."""
    try:
        server = ThreadingHTTPServer(
            (host, port), _handler(paths, "Deal price history", item_identifiers, validate_pc)
        )
    except OSError as exc:
        print(f"dashboard error: {exc}", file=sys.stderr)
        return 1
    browser_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    url = f"http://{browser_host}:{server.server_port}/"
    print(f"dashboard listening at {url}", file=sys.stdout, flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("dashboard stopped", file=sys.stdout)
    finally:
        server.server_close()
    return 0
