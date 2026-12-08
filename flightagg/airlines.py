"""Airline lookup: IATA code from a flight number or name, official site links, logo URLs.

data/airlines.json maps IATA code -> {name, url (official home page), aka?, deeplink?}.
`deeplink` is a search URL template ({origin} {dest} {date} {passengers}) and is only set where the
pattern is well known; every other airline links to its home page.
"""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, urlsplit

LOGO_URL = "https://www.gstatic.com/flights/airline_logos/70px/{}.png"
_DATA = json.loads((Path(__file__).parent / "data" / "airlines.json").read_text(encoding="utf-8"))
_NUM = re.compile(r"([A-Z0-9]{2})\s*\d{1,4}[A-Z]?")
_CODE = re.compile(r"[A-Z0-9]{2}")
_SPLIT = re.compile(r"[^a-z0-9]+")
_GENERIC = {"airlines", "airline", "airways", "airway", "lines", "line", "inc", "international", "intl", "the", "of"}
_TRANS = str.maketrans({"ø": "o", "ß": "ss", "æ": "ae", "œ": "oe", "ł": "l"})


def _norm(name, strip=False):
    """Casefolded, accent-free, punctuation-free name; strip=True also drops generic words (airlines, airways...)."""
    text = unicodedata.normalize("NFKD", str(name or "").casefold().translate(_TRANS))
    words = _SPLIT.split("".join(c for c in text if not unicodedata.combining(c)).replace("'", ""))
    return " ".join(w for w in words if w and not (strip and w in _GENERIC))


def _index():
    full, short = {}, {}
    for code, a in _DATA.items():
        for name in (a["name"], *a.get("aka", ())):
            full.setdefault(_norm(name), code)
            short.setdefault(_norm(name, strip=True), code)
    return full, short


_FULL, _SHORT = _index()


def get(code):
    """{name, url, ...} for an IATA code, else None."""
    return _DATA.get(str(code or "").upper())


def code_from_flight_number(flight_num):
    """Carrier prefix of the FIRST flight number ('B6 123', 'U2123', '9W 4', 'EI104/EI154'), else None."""
    first = str(flight_num or "").split("/")[0].strip().upper()
    m = _NUM.fullmatch(first)
    return m[1] if m and not m[1].isdigit() else None  # IATA codes always hold a letter


def code_from_name(name):
    """Match 'American', 'Delta Air Lines', 'JetBlue Airways'... to an IATA code, else None."""
    return _FULL.get(_norm(name)) or _SHORT.get(_norm(name, strip=True))


def same_airline(a, b):
    """Whether two names mean the same carrier: 'American' and 'American Airlines' do."""
    code = code_from_name(a)
    return str(a).strip().casefold() == str(b).strip().casefold() or bool(code and code == code_from_name(b))


@lru_cache(maxsize=4096)
def resolve_iata(flight_num, airline=None):
    """Carrier code for a flight. A known prefix wins, then the airline name, then an unlisted prefix."""
    prefix = code_from_flight_number(flight_num)
    if prefix in _DATA:
        return prefix
    return code_from_name(airline) or prefix


def logo_url(iata):
    iata = str(iata or "").upper()
    return LOGO_URL.format(iata) if _CODE.fullmatch(iata) else None


def safe_http_url(url):
    """The URL if it is an absolute http(s) URL, else None."""
    url = str(url or "").strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    return url if parts.scheme in ("http", "https") and parts.netloc else None


def booking_url(iata, origin, dest, day, passengers=1):
    """Official-site link for an airline: its search deep link if it has one, else its home page.
    None for airlines we do not know (callers fall back to something else)."""
    a = get(iata)
    if not a:
        return None
    tpl = a.get("deeplink")
    if tpl:
        return tpl.format(origin=quote(str(origin)), dest=quote(str(dest)), date=quote(str(day)),
                          passengers=max(1, int(passengers or 1)))
    return a["url"]
