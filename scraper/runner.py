"""The poll loop: fetch, dedupe, match, gate, log, notify.

The gates run in a fixed order, because the order is load-bearing:

1. within-batch dedupe by ``Source:Id`` (a source can legitimately return the
   same product twice in one poll)
2. skip notifications for anything already in ``seen.json`` while still
   recording its current price for the history chart
3. category match, then the resolved-category allow-list
4. discount floor
5. per-category price ceiling (retailer searches only - curated feeds are
   exempt, since everything they surface is already somebody's deal post)
6. the optional for-parts description check
7. condition, price floor / record-low, tax, per-unit price, alert banner

Only items the loop actually finished evaluating are marked seen, so a crash
mid-loop leaves them eligible for the next poll instead of silently losing
them.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field

from . import notify
from .config import ConfigError, active_mode, load_config, repo_root, resolve_paths, resolved_category_map
from .matching import canonical_item_identity, item_condition, match_title
from .pricing import discount_amount, price_per_unit, price_with_tax
from .sources import SourceUnavailable, build_source_hub
from .state import (
    add_seen_ids,
    get_price_floor,
    load_seen_ids,
    record_price_observation,
    seed_price_history_from_log,
    set_price_floor,
    write_deal_log,
    write_error_log,
    write_source_error,
)
from .web import serve_dashboard


@dataclass
class MatchedDeal:
    """One listing that survived every gate."""

    source: str
    category: str
    title: str
    price: float | None = None
    price_with_tax: float | None = None
    discount: float | None = None
    units: int | None = None
    price_per_unit: float | None = None
    url: str | None = None
    image: str | None = None
    condition: str = "New"
    is_new_low: bool = False
    is_alert: bool = False
    item_id: str | None = None
    item_identifier: str | None = None
    item_label: str | None = None


@dataclass
class RunResult:
    """What one run produced."""

    matched: list[MatchedDeal] = field(default_factory=list)
    new_ids: list[str] = field(default_factory=list)
    source_errors: int = 0


def dedupe_within_batch(deals):
    """Keep the first item per ``Source:Id``, preserving fetch order."""
    seen_keys = set()
    unique = []
    for deal in deals:
        key = f"{deal.source}:{deal.id}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        unique.append(deal)
    return unique


def _fetch(hub, config, error_log, source_name, adapter, query=None, logged=None, notices=None):
    """Fetch one source, isolating failures to that source.

    ``logged`` carries the messages already written this run: the same
    unavailable source is called once per category, and one line per source per
    cycle is enough to say so. ``notices`` collects the same messages so a dry
    run can print them instead of leaving the failure only in ``errors.log``.
    """
    def report(message):
        if logged is not None:
            if message in logged:
                return
            logged.add(message)
        write_source_error(config, error_log, source_name, message)
        if notices is not None:
            notices.append(f"{source_name}: {message}")

    try:
        return hub.for_adapter(adapter).fetch(query)
    except SourceUnavailable as exc:
        report(str(exc))
    except Exception as exc:  # noqa: BLE001 - one bad source must not kill the run
        report(f"{type(exc).__name__}: {exc}")
    return []


def collect_raw_deals(config, hub, error_log, notices=None) -> list:
    """Fetch every configured source for the active mode's category map."""
    deals = []
    sources = config.get("sources") or {}
    logged: set[str] = set()

    # Curated feeds take no query: every item they surface is already
    # somebody's "this is a deal" post.
    for entry in sources.get("feeds") or []:
        deals.extend(
            _fetch(hub, config, error_log, entry["name"], entry["adapter"], logged=logged, notices=notices)
        )

    # Retail searches: one call per source/category pair, using whichever
    # category map the active matching mode resolved.
    restricted = sources.get("categories") or {}
    for category, settings in resolved_category_map(config).items():
        for entry in sources.get("retailers") or []:
            allowed = restricted.get(entry["name"])
            if allowed and category not in allowed:
                continue
            deals.extend(
                _fetch(
                    hub,
                    config,
                    error_log,
                    f"{entry['name']}:{category}",
                    entry["adapter"],
                    settings["query"],
                    logged=logged,
                    notices=notices,
                )
            )

    return deals


def _evaluate(config, hub, item, error_log, floors, resolved):
    """Run one item through the gates. Returns a MatchedDeal or None."""
    match = match_title(item.title, config.get("matching"))
    # The query list alone does not restrict a watcher: curated feeds can
    # contain anything, so this allow-list is the real category gate.
    if not match or match.category not in resolved:
        return None

    price = item.price
    discount = item.discount
    if not discount and price:
        discount = discount_amount(item.title, price)
    if discount and discount < (config.get("discountFloor") or 0):
        return None

    gated_sources = [entry["name"] for entry in (config.get("sources") or {}).get("retailers") or []]
    ceilings = config.get("priceCeilings") or {}
    if item.source in gated_sources and price:
        ceiling = ceilings.get(match.category)
        if ceiling is not None and price > ceiling:
            return None

    if item.source in (config.get("sources") or {}).get("forPartsCheck") or []:
        adapter = hub.for_source_name(item.source)
        check = getattr(adapter, "item_is_for_parts", None)
        if check is not None:
            try:
                if check(item.id):
                    return None
            except Exception as exc:  # noqa: BLE001 - fail closed on a bad check
                write_error_log(error_log, item.source, f"Layer 2 description check failed for {item.id}: {exc}")
                return None

    condition = item_condition(item.title)
    is_new_low = False
    if price:
        floor_key = f"{match.category}:{condition}"
        existing = get_price_floor(floors, floor_key, error_log)
        if existing is not None and price < existing:
            is_new_low = True
        set_price_floor(floors, floor_key, price if existing is None else min(existing, price))

    # A category that declares alertUnits (RAM: 32) only alerts on an exact
    # unit match; one that declares none alerts on price alone.
    alert_units = resolved[match.category].get("alertUnits")
    units_match = match.units == alert_units if alert_units is not None else True
    ceiling = ceilings.get(match.category)
    is_alert = bool(units_match and price and ceiling is not None and price <= ceiling)

    identity = canonical_item_identity(item.title, match.category, config.get("itemIdentifiers"))
    return MatchedDeal(
        source=item.source,
        category=match.category,
        title=item.title,
        price=price,
        price_with_tax=price_with_tax(price, config.get("taxRate") or 0) if price else None,
        discount=discount,
        units=match.units,
        price_per_unit=price_per_unit(price, match.units) if price and match.units else None,
        url=item.url,
        image=item.image,
        condition=condition,
        is_new_low=is_new_low,
        is_alert=is_alert,
        item_id=item.id,
        item_identifier=identity[0] if identity else None,
        item_label=identity[1] if identity else None,
    )


def _history_key(deal: MatchedDeal) -> str:
    """Return a readable, stable series key for one listing."""
    if deal.item_identifier:
        return f"{deal.category}:{deal.condition}:item:{deal.item_identifier}"
    identity = deal.item_id or deal.url or deal.title
    return f"{deal.category}:{deal.condition}:{deal.source}:{identity}"


def _history_candidate(config, item, resolved) -> MatchedDeal | None:
    """Rebuild the small identity needed to record a seen listing's new price."""
    match = match_title(item.title, config.get("matching"))
    if not match or match.category not in resolved or item.price is None:
        return None
    identity = canonical_item_identity(item.title, match.category, config.get("itemIdentifiers"))
    return MatchedDeal(
        source=item.source,
        category=match.category,
        title=item.title,
        price=item.price,
        units=match.units,
        url=item.url,
        image=item.image,
        condition=item_condition(item.title),
        item_id=item.id,
        item_identifier=identity[0] if identity else None,
        item_label=identity[1] if identity else None,
    )


def _record_history(paths, deal: MatchedDeal, history_limit: int) -> None:
    """Append one item point plus its backwards-compatible category aggregate."""
    item_key = _history_key(deal)
    record_price_observation(
        paths["price_history"],
        item_key,
        deal.price,
        deal.source,
        deal.title,
        deal.url,
        max_points=history_limit,
        image=deal.image,
        item_id=deal.item_id,
        item_identifier=deal.item_identifier,
        item_label=deal.item_label,
        category=deal.category,
        condition=deal.condition,
    )
    record_price_observation(
        paths["price_history"],
        f"{deal.category}:{deal.condition}",
        deal.price,
        deal.source,
        deal.title,
        deal.url,
        aggregate=True,
        max_points=history_limit,
        image=deal.image,
        item_id=deal.item_id,
        item_identifier=deal.item_identifier,
        item_label=deal.item_label,
        category=deal.category,
        condition=deal.condition,
    )


def run_once(config, hub, *, dry_run=False, root=None, out=None) -> RunResult:
    """Run one poll cycle."""
    out = out or sys.stdout
    paths = resolve_paths(config, root)
    error_log = paths["error_log"]
    resolved = resolved_category_map(config)
    history_limit = int((config.get("runtime") or {}).get("priceHistoryMaxPoints") or 500)
    seed_price_history_from_log(paths["log"], paths["price_history"], history_limit)
    result = RunResult()

    seen = load_seen_ids(paths["seen"], error_log)
    notices: list[str] = []
    raw = collect_raw_deals(config, hub, error_log, notices)
    raw = dedupe_within_batch(raw)

    for item in raw:
        key = f"{item.source}:{item.id}"
        if key in seen:
            try:
                observed = _history_candidate(config, item, resolved)
                if observed:
                    _record_history(paths, observed, history_limit)
            except Exception as exc:  # noqa: BLE001 - history must not stop a deal run
                write_error_log(error_log, "History", f"{type(exc).__name__}: {exc}")
            continue
        evaluated = True
        try:
            deal = _evaluate(config, hub, item, error_log, paths["price_floors"], resolved)
            if deal:
                result.matched.append(deal)
                if deal.price is not None:
                    try:
                        _record_history(paths, deal, history_limit)
                    except Exception as exc:  # noqa: BLE001 - history must not stop a deal run
                        write_error_log(error_log, "History", f"{type(exc).__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001 - one bad item must not kill the run
            evaluated = False
            write_error_log(error_log, "Match", f"{type(exc).__name__}: {exc}")
        finally:
            # Only finished items are marked seen: an item that blew up stays
            # eligible for retry on the next poll.
            if evaluated:
                result.new_ids.append(key)

    if dry_run:
        # A dry run still updates price floors, and never marks anything seen.
        # Sources that could not run are reported here rather than left to look
        # like a search that simply found nothing.
        for notice in notices:
            print(f"source unavailable: {notice}", file=out)
        for deal in result.matched:
            print(notify.format_deal_listing(deal), file=out)
            print(file=out)
        return result

    notify_title = (config.get("watcher") or {}).get("notifyTitle") or "Deal Watcher"
    for deal in result.matched:
        # The CSV log is the source of truth, so it is written first and
        # unconditionally; notification failure must not lose the record.
        write_deal_log(paths["log"], deal)
        try:
            notify.notify_deal(deal, notify_title, out)
        except Exception as exc:  # noqa: BLE001 - one bad notification must not kill the run
            write_error_log(error_log, "Notify", f"{type(exc).__name__}: {exc}")

    if result.new_ids:
        add_seen_ids(paths["seen"], result.new_ids)
    return result


def main(argv=None, root=None) -> int:
    """CLI entry point for ``python -m scraper``.

    ``root`` is the checkout the state files are resolved against; it defaults
    to this package's own checkout and exists so tests can run against a
    throwaway directory.
    """
    parser = argparse.ArgumentParser(
        prog="python -m scraper",
        description="Poll the configured deal sources and report matches.",
    )
    parser.add_argument("--dry-run", action="store_true", help="print matches instead of logging/notifying them")
    parser.add_argument("--config", help="path to config.json (default: ./config.json)")
    parser.add_argument("--defaults", help="path to the versioned defaults (default: ./config.example.json)")
    parser.add_argument(
        "--fixture",
        help="read raw deals from this JSON file instead of live sources (offline run)",
    )
    parser.add_argument("--serve", action="store_true", help="serve the local price-history browser dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="dashboard bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="dashboard port (default: 8765)")
    parser.add_argument("--open", dest="open_browser", action="store_true", help="open the dashboard in your browser")
    args = parser.parse_args(argv)

    root = root or repo_root()
    try:
        config = load_config(args.config, args.defaults)
        if args.serve:
            paths = resolve_paths(config, root)
            history_limit = int((config.get("runtime") or {}).get("priceHistoryMaxPoints") or 500)
            seed_price_history_from_log(paths["log"], paths["price_history"], history_limit)
            return serve_dashboard(
                paths,
                host=args.host,
                port=args.port,
                open_browser=args.open_browser,
                item_identifiers=config.get("itemIdentifiers"),
                validate_pc=active_mode(config) == "pc",
            )
        hub = build_source_hub(config, fixture_path=args.fixture)
    except ConfigError as exc:
        # A hand-run CLI says what went wrong and exits non-zero.
        write_error_log(root / "errors.log", "Startup", str(exc))
        print(f"startup error: {exc}", file=sys.stderr)
        return 1
    except SourceUnavailable as exc:
        print(f"startup error: {exc}", file=sys.stderr)
        return 1

    result = run_once(config, hub, dry_run=args.dry_run, root=root)
    if args.dry_run and not result.matched:
        print("no matching deals", file=sys.stdout)
    return 0
