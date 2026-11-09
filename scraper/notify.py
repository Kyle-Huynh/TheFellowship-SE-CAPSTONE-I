"""Deal formatting and the console notification channel.

No Windows toast dependency: the notification is printed, which is the one
delivery channel that works everywhere this package runs.
"""

from __future__ import annotations

import sys

ALERT_BANNER = "\U0001f6a8 [ALERT] \U0001f6a8\n"
RECORD_LOW = "\u2b50 RECORD LOW \u2b50\n"

# Property order of the dry-run listing.
LISTING_FIELDS = (
    ("Source", "source"),
    ("Category", "category"),
    ("Title", "title"),
    ("Price", "price"),
    ("PriceWithTax", "price_with_tax"),
    ("Discount", "discount"),
    ("Units", "units"),
    ("PricePerUnit", "price_per_unit"),
    ("Url", "url"),
    ("Condition", "condition"),
    ("IsNewLow", "is_new_low"),
    ("IsAlert", "is_alert"),
    ("Image", "image"),
)


def format_number(value) -> str:
    """Render a price without a trailing ``.0``: 120, not 120.0."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        text = f"{value:.2f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    return str(value)


def format_deal_text(deal) -> str:
    """The one-line deal summary plus its URL, with any banner above it."""
    banner = ALERT_BANNER if deal.is_alert else ""
    discount_text = f" - ${format_number(deal.discount)} off" if deal.discount else " - discount unconfirmed"
    condition_text = f" [{deal.condition}]" if deal.condition and deal.condition != "New" else ""

    summary = (
        f"[{deal.category}]{condition_text} {deal.title} - ${format_number(deal.price)}"
        f" (+tax ${format_number(deal.price_with_tax)}){discount_text} - {deal.source}"
    )

    if deal.is_new_low:
        # Uppercase only the summary, never the Url - several retailers use
        # case-sensitive URL segments, and a mangled link would break the one
        # thing a notification must always do.
        return f"{banner}{RECORD_LOW}{summary.upper()}\n{deal.url}"

    return f"{banner}{summary}\n{deal.url}"


def format_deal_listing(deal) -> str:
    """Vertical field listing for dry runs: one ``Label : value`` line each."""
    width = max(len(label) for label, _ in LISTING_FIELDS)
    lines = []
    for label, attribute in LISTING_FIELDS:
        value = getattr(deal, attribute, None)
        if value is None:
            rendered = ""
        elif isinstance(value, bool):
            rendered = "True" if value else "False"
        elif isinstance(value, (int, float)):
            rendered = format_number(value)
        else:
            rendered = str(value)
        lines.append(f"{label:<{width}} : {rendered}")
    return "\n".join(lines)


def notify_deal(deal, title: str, stream=None) -> None:
    """Announce one deal on the console."""
    stream = stream or sys.stdout
    print(title, file=stream)
    print(format_deal_text(deal), file=stream)
