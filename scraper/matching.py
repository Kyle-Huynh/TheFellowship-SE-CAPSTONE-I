"""Category matching: the built-in PC matcher and the config-driven generic matcher.

Both return the same ``MatchResult`` so nothing downstream needs to know which
one ran. Patterns are regular expressions matched case-insensitively.

The PSU *category* branch of the PC matcher runs here. External PSU quality
lookups are intentionally outside this small terminal scraper.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class MatchResult:
    """What a title matched: a category, plus optional unit count/label."""

    category: str
    units: int | None = None
    unit_label: str | None = None


# --- Whole-system exclusion -------------------------------------------------
#
# A prebuilt desktop or gaming laptop that merely SPECS a matching part is not
# a standalone-part listing. This is shared by every category branch that
# greps for a spec substring (a prebuilt listing its 32GB of RAM or its 1200W
# PSU false-matches those categories the same way a laptop listing its RTX
# 5060 Ti false-matches GPU).
#
# Deliberately 2-word phrases ("gaming pc"/"gaming laptop"/"gaming desktop"),
# NOT the bare word "gaming" - component product lines routinely use "Gaming"
# in their own name ("TUF Gaming", MSI "Gaming Trio"), and those must still
# match.
_GAMING_SYSTEM = r"gaming[\s-]*(?:pc|laptop|desktop)"
_DESKTOP_SYSTEM = r"desktop\s+(?:computer|pc)"
_MINI_SYSTEM = r"mini[\s-]*(?:pc|computer|desktop)"
_LAPTOP_SYSTEM = r"(?:laptop|notebook)"

# RAM is routinely marketed by target use-case/form-factor ("for gaming
# desktops", "laptop RAM"), so a system phrase directly describing a
# RAM/memory product does not make the listing a whole system.
_MEMORY_WORD = r"(?:ram|memory|sodimm|dimm|upgrade)"

# A competing system-defining signal elsewhere in the title overrides that
# local RAM-word adjacency: a standalone RAM stick never also names a GPU
# model, a CPU model, or a screen-size/refresh-rate spec.
_CPU_MODEL = (
    r"\b(?:core\s+i[3579]|ryzen\s+\d{1,2}(?!\d*\.\d)|core\s+ultra\s+\d"
    r"|(?:ryzen|core)\s+(?:ultra\s+)?(?:processor|cpu))\b"
)
_GPU_MODEL = r"\b(?:(?:rtx|gtx|rx)\s*-?\s*\d{3,4}|geforce|radeon|nvidia)\b"
_SCREEN_SPEC = (
    r'\d+\.?\d*\s*"'
    r"|\d+\.?\d*\s*-?\s*inch\b"
    r"|\d+\s*Hz\b"
)

# A CPU/GPU mention inside a compatibility clause means "this RAM works WITH
# such systems", not "this IS such a system". Only the unambiguous trigger
# phrases qualify - a bare "for" is NOT safe ("great for Core i9 gamers" is
# ordinary marketing copy for a system's own part).
_WIDE_TRIGGER = r"(?:compatible\s+with|works?\s+with|designed\s+for)\s+(?:\w+\s+){0,4}"
_COMPAT_CLAUSE_END = re.compile(r"(?:" + _WIDE_TRIGGER + r")(?:(?:and|,)\s+(?:\w+\s+){0,4})*$", re.I)


def _has_model_signal(title: str, pattern: str) -> bool:
    """True if ``pattern`` hits outside any compatibility clause."""
    for hit in re.finditer(pattern, title, re.I):
        if _COMPAT_CLAUSE_END.search(title[: hit.start()]):
            continue
        return True
    return False


def _describes_memory(title: str, system_word: str) -> bool:
    """True if the system phrase is directly describing a RAM/memory product."""
    local = re.search(
        r"\b" + system_word + r"(?:\s*/\s*(?:laptop|notebook))?\s*\(?\s*(?:gaming\s+)?" + _MEMORY_WORD + r"\b",
        title,
        re.I,
    ) or re.search(r"\b(?:ram|memory|sodimm|dimm)\s+(?:gaming\s+)?" + system_word + r"\b", title, re.I)
    if not local:
        return False

    competing = (
        _has_model_signal(title, _GPU_MODEL)
        or _has_model_signal(title, _CPU_MODEL)
        or bool(re.search(_SCREEN_SPEC, title, re.I))
    )
    return not competing


def is_whole_system_listing(title: str) -> bool:
    """True for a whole prebuilt desktop/laptop listing rather than a standalone part."""
    if re.search(r"\b" + _GAMING_SYSTEM + r"\b", title, re.I) and not _describes_memory(title, _GAMING_SYSTEM):
        return True
    if re.search(r"\b" + _DESKTOP_SYSTEM + r"\b", title, re.I) and not _describes_memory(title, _DESKTOP_SYSTEM):
        return True
    if re.search(r"\b" + _MINI_SYSTEM + r"\b", title, re.I) and not _describes_memory(title, _MINI_SYSTEM):
        return True
    if re.search(r"\b(?:prebuilt|workstation)\b", title, re.I):
        return True
    if re.search(r"\b" + _LAPTOP_SYSTEM + r"\b", title, re.I) and not _describes_memory(title, _LAPTOP_SYSTEM):
        return True
    return False


def is_gpu_accessory_listing(title: str) -> bool:
    """True for GPU power/cable/adapter listings rather than graphics cards."""
    return bool(_GPU_ACCESSORY.search(title or ""))


# --- PC matcher -------------------------------------------------------------

_ACCESSORY = re.compile(r"\b(?:cooler|heatsink|waterblock|aio|liquid\s*cool\w*|bracket|mounting\s*kit)\b", re.I)
_CPU_5800X3D = re.compile(r"\b5800\s*x3d\b", re.I)
_AM4_CHIPSET = re.compile(r"\b(?:B550|X570S?)\b", re.I)
_MOTHERBOARD_WORD = re.compile(r"\b(?:motherboard|mobo|mainboard)\b", re.I)
_PSU_1200W = re.compile(r"\b1200[\s-]*w(?:att)?\b", re.I)
_GPU_5060TI = re.compile(r"(?<!\d)5060\s*-?\s*ti\b", re.I)
_GPU_ACCESSORY = re.compile(
    r"\b(?:gpu\s+(?:power\s+)?(?:adapter|cable|connector)"
    r"|(?:12vhpwr|12v-?2x6)\b.*\b(?:adapter|cable|connector)"
    r"|water\s*(?:cooling\s*)?block|waterblock)\b",
    re.I,
)
_GPU_16GB = re.compile(r"\b16\s*-?\s*gb\b", re.I)
_DDR4 = re.compile(r"\bDDR4\b", re.I)
_RAM_BRAND_ALLOWLIST = re.compile(
    r"(?:\bCORSAIR\b|\bG[.\s-]*SKILL\b|\bKINGSTON\b|\bCRUCIAL\b|\bTEAM\s*GROUP\b|\bTEAMGROUP\b|\bT[\s-]*FORCE\b)",
    re.I,
)
_LAPTOP_MEMORY = re.compile(r"\bso-?dimm\b", re.I)
_LAPTOP_RAM_PHRASE = re.compile(
    r"\b(?:laptop|notebook)s?\s*(?:/\s*(?:laptop|notebook)s?)?\s*(?:computer\s+)?(?:ram|memory)\b", re.I
)
# Case-sensitive on purpose: titles write "32GB", not "32gb", and matching the
# uppercase form keeps the capacity rule from catching stray lowercase text.
_RAM_CAPACITY = re.compile(r"(\d{2,3})\s*GB")


def match_pc_title(title: str) -> MatchResult | None:
    """Match one title against the built-in PC part rules.

    Branch order is load-bearing: Bundle is checked before the single-part
    branches so a combo is not mislabeled CPU, and RAM is checked last because
    a real motherboard or CPU listing routinely states "DDR4" as a supported
    memory spec.
    """
    # A supported-CPU list is not an included processor, even if the seller
    # calls the motherboard a "combo". Keep it out of CPU/bundle price history.
    if _MOTHERBOARD_WORD.search(title) and re.search(r"\bsupports?\b.*5800\s*x3d", title, re.I):
        if _AM4_CHIPSET.search(title) and not is_whole_system_listing(title) and not _ACCESSORY.search(title):
            return MatchResult("Motherboard")
        return None
    # Bundle: CPU + AM4 motherboard combo. B550/X570/X570S are AM4-exclusive
    # chipsets, so the chipset code alone implies AM4 - a real listing that
    # never spells out "AM4" is still unambiguous.
    if _CPU_5800X3D.search(title) and _AM4_CHIPSET.search(title) and _MOTHERBOARD_WORD.search(title):
        if _ACCESSORY.search(title):
            return None
        if is_whole_system_listing(title):
            return None
        return MatchResult("Bundle")

    if _PSU_1200W.search(title):
        if is_whole_system_listing(title):
            return None
        return MatchResult("PSU", units=1200, unit_label="watt")

    if _GPU_5060TI.search(title):
        if _GPU_ACCESSORY.search(title):
            return None
        if is_whole_system_listing(title):
            return None
        # The 5060 Ti ships in 8GB and 16GB VRAM configs; only 16GB is wanted,
        # and every 8GB listing states "8GB" plainly, so requiring "16GB" is a
        # reliable positive signal rather than an absence-based guess.
        if not _GPU_16GB.search(title):
            return None
        # GPUs have no natural per-unit price metric, so units stay None.
        return MatchResult("GPU")

    if _CPU_5800X3D.search(title):
        # A cooler listing its socket compatibility is not itself a CPU.
        if _ACCESSORY.search(title):
            return None
        if is_whole_system_listing(title):
            return None
        return MatchResult("CPU")

    if _AM4_CHIPSET.search(title) and _MOTHERBOARD_WORD.search(title):
        if _ACCESSORY.search(title):
            return None
        if is_whole_system_listing(title):
            return None
        return MatchResult("Motherboard")

    if _DDR4.search(title):
        if is_whole_system_listing(title):
            return None
        if re.search(r"\bmotherboard\b.*\b(?:combo|kit)\b", title, re.I):
            return None
        # Fail closed to RAM makers with current official DRAM warranty
        # coverage. Product-line aliases are included because retailer titles
        # often say "T-FORCE" without "TEAMGROUP".
        if not _RAM_BRAND_ALLOWLIST.search(title):
            return None
        # Desktop RAM only: SODIMM kits and anything that says "laptop RAM"
        # are legitimate standalone products but are not wanted.
        if _LAPTOP_MEMORY.search(title) or _LAPTOP_RAM_PHRASE.search(title):
            return None
        best = 0
        for hit in _RAM_CAPACITY.finditer(title):
            best = max(best, int(hit.group(1)))
        if best >= 32:
            return MatchResult("RAM", units=best, unit_label="GB")
        return None

    return None


# --- Generic (config-driven) matcher ---------------------------------------


def rule_matches(title: str, rule: dict) -> bool:
    """Evaluate one generic rule against a title.

    Rules read exactly like the sentence they encode::

        "includeAny": ["cessna 172", "piper pa-28"]   <- at least one must hit
        "includeAll": ["projector"]                   <- every one must hit
        "excludeAny": ["for parts", "rc plane"]       <- none may hit

    Empty or absent lists are simply not checked, so a category with only
    excludeAny is "everything except these".
    """
    rule = rule or {}
    include_any = rule.get("includeAny") or []
    if include_any and not any(re.search(pattern, title, re.I) for pattern in include_any):
        return False

    for pattern in rule.get("includeAll") or []:
        if not re.search(pattern, title, re.I):
            return False

    for pattern in rule.get("excludeAny") or []:
        if re.search(pattern, title, re.I):
            return False

    return True


def match_generic_title(title: str, rules) -> MatchResult | None:
    """First matching category wins, in config order.

    Accepts either the full ``matching.generic`` block (with a ``categories``
    key) or a bare category map. Unit extraction is optional per category:
    with ``units.pattern`` set, the first capture group of the first regex hit
    becomes units and ``units.label`` becomes the unit label.
    """
    if not rules:
        return None
    categories = rules.get("categories") if isinstance(rules, dict) else None
    categories = categories if categories is not None else rules
    if not categories:
        return None

    for name, rule in categories.items():
        if not rule_matches(title, rule):
            continue

        units = None
        unit_label = None
        units_rule = (rule or {}).get("units") or {}
        pattern = units_rule.get("pattern")
        if pattern:
            hit = re.search(pattern, title, re.I)
            if hit and hit.groups():
                units = int(hit.group(1))
                unit_label = units_rule.get("label")

        return MatchResult(name, units=units, unit_label=unit_label)

    return None


def match_title(title: str, match_config=None) -> MatchResult | None:
    """Match one title using the configured mode (``pc`` by default)."""
    if isinstance(match_config, dict) and match_config.get("mode") == "generic":
        return match_generic_title(title, match_config.get("generic"))
    return match_pc_title(title)


# --- Small shared helpers ---------------------------------------------------


def item_condition(title: str) -> str:
    """Condition label from a title: Refurbished / Open Box / Used / New."""
    if re.search("refurb", title, re.I):
        return "Refurbished"
    if re.search("open box", title, re.I):
        return "Open Box"
    if re.search(r"\bused\b", title, re.I):
        return "Used"
    return "New"


def canonical_item_identity(title: str, category: str, identifiers=None) -> tuple[str, str] | None:
    """Return the configured product identity for a title, if one matches.

    Identifiers are deliberately data-driven: users can add model aliases in
    ``config.json`` without changing the matcher or source adapters.
    """
    if not isinstance(identifiers, list):
        return None
    normalized_title = re.sub(r"[^a-z0-9]+", "", str(title).casefold())
    for rule in identifiers:
        if not isinstance(rule, dict) or str(rule.get("category") or "").casefold() != str(category).casefold():
            continue
        # Pattern rules can distinguish variants; unlike aliases their names are
        # display-only, so a short name cannot bypass a capacity/color exclusion.
        if rule.get("includeAll") or rule.get("includeAny"):
            if rule_matches(title, rule) and rule.get("id"):
                return str(rule["id"]), str(rule.get("name") or rule["id"])
            continue
        aliases = [rule.get("name"), *(rule.get("aliases") or [])]
        matched = False
        for alias in aliases:
            if not isinstance(alias, str):
                continue
            alias_text = re.sub(r"[^a-z0-9]+", "", alias.casefold())
            if alias_text and alias_text in normalized_title:
                matched = True
                break
        if not matched:
            continue
        identifier = str(rule.get("id") or "").strip()
        if identifier:
            return identifier, str(rule.get("name") or identifier)
    return None


_FOR_PARTS_PATTERNS = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        r"\bfor\s+parts\b",
        r"\bnot\s+working\b",
        r"\bas[\s-]?is\b",
        r"\bbroken\b",
        r"\bdoes(?:n'?t| not)\s+work\b",
        r"\bno\s+power\b",
        r"\bwon'?t\s+(?:turn\s+on|power\s+on|boot)\b",
        r"\bcracked\b",
        r"\bdead\b",
        r"\bfor\s+repair\b",
        r"\bparts\s+only\b",
        r"\bnon[\s-]?functional\b",
    )
)


def is_for_parts_listing(text: str) -> bool:
    """True if listing text reads as a broken/for-parts item.

    Deliberately fail-closed: "broken in" as a positive break-in descriptor
    still matches "broken", which is an accepted false positive rather than a
    special case that could miss genuine "broken" reports.
    """
    if not text:
        return False
    return any(pattern.search(text) for pattern in _FOR_PARTS_PATTERNS)
