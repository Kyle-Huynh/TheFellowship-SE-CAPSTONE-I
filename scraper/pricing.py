"""Price math: tax, per-unit price, and discount parsing.

Pattern precedence in :func:`discount_amount`: explicit "$X off" / "-$X" /
"save $X" phrasing wins over derived was/now math, which wins over %-off
derivation - first match governs.
"""

from __future__ import annotations

import re

# Fallback only. The runner always passes config's taxRate.
DEFAULT_TAX_RATE = 0.07738

_DASH_DOLLARS = re.compile(r"-\s*\$([\d,]+(?:\.\d{1,2})?)")
_SAVE_DOLLARS = re.compile(r"(?i)save\s*\$([\d,]+(?:\.\d{1,2})?)")
_DOLLARS_OFF = re.compile(r"\$([\d,]+(?:\.\d{1,2})?)\s*off")
_WAS_DOLLARS = re.compile(r"(?i)was\s*\$([\d,]+(?:\.\d{1,2})?)")
_PERCENT_OFF = re.compile(r"(?i)(\d{1,2})\s*%\s*off")


def price_with_tax(price: float, tax_rate: float = DEFAULT_TAX_RATE) -> float:
    """Price including tax, rounded to cents."""
    return round(price * (1 + tax_rate), 2)


def price_per_unit(price: float, units) -> float | None:
    """Price divided by unit count (e.g. dollars per GB), or None without units."""
    if not units or units <= 0:
        return None
    return round(price / units, 2)


def _dollars(match) -> float:
    return round(float(match.group(1).replace(",", "")), 2)


def discount_amount(text: str, current_price: float) -> float | None:
    """Discount in dollars parsed out of listing text, or None if not derivable."""
    if not text:
        return None

    for pattern in (_DASH_DOLLARS, _SAVE_DOLLARS, _DOLLARS_OFF):
        hit = pattern.search(text)
        if hit:
            return _dollars(hit)

    hit = _WAS_DOLLARS.search(text)
    if hit:
        original = _dollars(hit)
        return round(original - current_price, 2) if original > current_price else None

    hit = _PERCENT_OFF.search(text)
    if hit:
        percent = float(hit.group(1)) / 100
        if 0 < percent < 1:
            return round(current_price * percent / (1 - percent), 2)
        return None

    return None
