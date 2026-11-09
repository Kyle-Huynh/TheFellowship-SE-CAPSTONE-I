"""Configuration loading for the deal scraper.

``config.json`` (gitignored, user-edited) is treated as an OVERLAY on top of
the versioned defaults in ``config.example.json``: deep-merged key by key, so
a config written for an older version of this scraper still gets every newer
key for free, and adding a key to the defaults never breaks an existing
install. Arrays are replaced wholesale, not concatenated - shortening
``sources.feeds`` must actually remove entries.

This module only reads files and returns plain dicts; it never writes or logs
configuration values.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

DEFAULT_CONFIG_NAME = "config.example.json"
USER_CONFIG_NAME = "config.json"
MODES = ("pc", "generic")


class ConfigError(Exception):
    """The effective config could not be loaded, or is not usable."""


def repo_root() -> Path:
    """The checkout this package lives in (``<root>/scraper/config.py``)."""
    return Path(__file__).resolve().parent.parent


def deep_merge(defaults, override):
    """Merge ``override`` over ``defaults``; override wins on conflicting leaves.

    Nested objects merge key by key so a partial nested override keeps the
    defaults' other keys. Arrays and scalars replace wholesale. A ``None``
    override keeps the default.
    """
    if override is None:
        return copy.deepcopy(defaults)
    if not isinstance(defaults, dict) or not isinstance(override, dict):
        return copy.deepcopy(override)

    merged = dict(defaults)
    for key, value in override.items():
        merged[key] = deep_merge(merged[key], value) if key in merged else copy.deepcopy(value)
    return merged


def read_json(path) -> dict:
    """Read one JSON object, raising ConfigError instead of silently returning None."""
    try:
        # utf-8-sig tolerates a BOM, which editors on Windows still add by
        # default.
        with open(path, encoding="utf-8-sig") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise ConfigError(f"config file not found: {path}") from exc
    except OSError as exc:
        raise ConfigError(f"could not read {path}: {exc}") from exc
    except ValueError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc


def active_mode(config) -> str:
    matching = config.get("matching") or {}
    return matching.get("mode") or "pc"


def resolved_category_map(config) -> dict[str, dict]:
    """The categories the watcher actually searches, keyed by category name.

    For the ACTIVE mode only:

    * ``pc``      - the built-in PC categories (``categories``), each with its
                    own query and alertUnits
    * ``generic`` - the rule-defined categories (``matching.generic.categories``),
                    each searched for its own optional query (or its name when
                    it has none)

    Returning one map for both modes keeps the runner mode-agnostic: switching
    to generic mode really does retarget the searches instead of leaving the
    PC queries running underneath the new rules.
    """
    resolved: dict[str, dict] = {}
    if active_mode(config) == "generic":
        rules = ((config.get("matching") or {}).get("generic") or {}).get("categories") or {}
        for name, rule in rules.items():
            rule = rule or {}
            resolved[name] = {"query": rule.get("query") or name, "alertUnits": rule.get("alertUnits")}
    else:
        for name, entry in (config.get("categories") or {}).items():
            entry = entry or {}
            resolved[name] = {"query": entry.get("query"), "alertUnits": entry.get("alertUnits")}
    return resolved


def _check_number(config, key):
    value = config.get(key)
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{key} must be a number, got {value!r}")


def validate_config(config) -> None:
    """Raise ConfigError when the effective config cannot drive a run."""
    if not isinstance(config, dict):
        raise ConfigError("config must be a JSON object")

    mode = active_mode(config)
    if mode not in MODES:
        raise ConfigError(f"matching.mode must be one of {MODES}, got {mode!r}")

    categories = resolved_category_map(config)
    if not categories:
        raise ConfigError(f"no categories resolved for mode {mode!r}: nothing to search for")
    for name, entry in categories.items():
        query = entry.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ConfigError(f"category {name!r} has no usable search query (mode {mode!r})")

    _check_number(config, "taxRate")
    _check_number(config, "discountFloor")

    runtime = config.get("runtime") or {}
    history_limit = runtime.get("priceHistoryMaxPoints")
    if history_limit is not None and (
        isinstance(history_limit, bool) or not isinstance(history_limit, (int, float)) or history_limit < 1
    ):
        raise ConfigError("runtime.priceHistoryMaxPoints must be a positive number")

    ceilings = config.get("priceCeilings")
    if ceilings is not None and not isinstance(ceilings, dict):
        raise ConfigError("priceCeilings must be an object of category -> price")

    sources = config.get("sources") or {}
    if not isinstance(sources, dict):
        raise ConfigError("sources must be an object")
    for key in ("feeds", "retailers"):
        entries = sources.get(key)
        if entries is None:
            continue
        if not isinstance(entries, list):
            raise ConfigError(f"sources.{key} must be a list")
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get("name") or not entry.get("adapter"):
                raise ConfigError(f"every sources.{key} entry needs a name and an adapter: {entry!r}")

    paths = config.get("paths") or {}
    if not isinstance(paths, dict):
        raise ConfigError("paths must be an object")

    identifiers = config.get("itemIdentifiers")
    if identifiers is not None:
        if not isinstance(identifiers, list):
            raise ConfigError("itemIdentifiers must be a list")
        for rule in identifiers:
            if not isinstance(rule, dict) or not rule.get("category") or not rule.get("id"):
                raise ConfigError("every itemIdentifiers entry needs a category and id")
            aliases = rule.get("aliases") or []
            if not isinstance(aliases, list) or any(not isinstance(alias, str) or not alias.strip() for alias in aliases):
                raise ConfigError("itemIdentifiers aliases must be a list of non-empty strings")
            for field in ("includeAll", "includeAny", "excludeAny"):
                patterns = rule.get(field, [])
                if not isinstance(patterns, list) or any(not isinstance(p, str) or not p.strip() for p in patterns):
                    raise ConfigError(f"itemIdentifiers {field} must be a list of non-empty patterns")
                for pattern in patterns:
                    try:
                        re.compile(pattern)
                    except re.error as exc:
                        raise ConfigError(f"itemIdentifiers {field}: {exc}") from exc


def load_config(path=None, default_path=None) -> dict:
    """Load the effective config: defaults from ``default_path`` overlaid by ``path``.

    A missing or malformed file raises ConfigError on purpose - a config that
    cannot be read must never silently degrade into a partially configured run.
    """
    root = repo_root()
    path = Path(path) if path else root / USER_CONFIG_NAME
    default_path = Path(default_path) if default_path else root / DEFAULT_CONFIG_NAME

    defaults = read_json(default_path)
    if not isinstance(defaults, dict):
        raise ConfigError(f"{default_path} must contain a JSON object")

    user = read_json(path)
    if not isinstance(user, dict):
        raise ConfigError(f"{path} must contain a JSON object")

    config = deep_merge(defaults, user)
    validate_config(config)
    return config


def resolve_paths(config, root=None) -> dict[str, Path]:
    """Resolve configured state/output paths without assuming a machine layout.

    Relative names live under ``root``; an explicit absolute path remains an
    intentional user override. ``~`` is expanded by the local user's platform.
    """
    root = Path(root) if root else repo_root()
    paths = config.get("paths") or {}

    def resolve(value, fallback):
        path = Path(value or fallback).expanduser()
        return path if path.is_absolute() else root / path

    return {
        "seen": resolve(paths.get("seen"), "seen.json"),
        "log": resolve(paths.get("log"), "deals_log.csv"),
        "error_log": resolve(paths.get("errorLog"), "errors.log"),
        "price_floors": resolve(paths.get("priceFloors"), "price-floors.json"),
        "price_history": resolve(paths.get("priceHistory"), "price-history.json"),
    }
