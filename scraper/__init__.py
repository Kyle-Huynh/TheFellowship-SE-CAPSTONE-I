"""Portable terminal web scraper.

Run it with ``python -m scraper --dry-run`` or ``python -m scraper`` for a real
poll. The retailer adapters (Micro Center, Best Buy, Amazon, eBay) use the
installed system browser through Selenium; everything else is standard
library. ``--fixture`` runs fully offline.

What is config-driven (``config.example.json`` versioned defaults overlaid with
your gitignored ``config.json``): the search queries, the active categories and
generic match/exclude rules, source routing and options, price/tax thresholds,
output paths, and credentials. What is deliberately NOT config-driven: the
built-in PC matcher (``matching.mode=pc``) keeps its fixed PC compatibility
rules and category names. ``matching.mode=generic`` is the reusable path for
other targets, where the categories and rules come entirely from config.

Modules:

    config    - config loading, deep overlay, category resolution, validation
    matching  - PC matcher (built-in parts) and the config-driven generic matcher
    pricing   - tax, per-unit price, discount parsing
    state     - seen ids, deal log, price floors, error log
    notify    - deal text/listing formatting and console notification
    browser   - lazy Selenium renderer for an installed Chrome, Edge, or Firefox
    sources   - source adapters (live feeds, retailer searches, and fixtures)
    runner    - the poll loop that wires the above together
    web       - dependency-free local price-history dashboard

The package uses the console as its notification channel and has no chat-bot
integration.
"""

__all__ = ["browser", "config", "matching", "notify", "pricing", "runner", "sources", "state"]
