"""Source registry."""
import os

from ..db import ApiStore
from .amadeus import AmadeusSource
from .base import FlightSource, SourceError  # noqa: F401
from .demo import DemoSource
from .serpapi import SerpApiSource


def _int(env, name, default):
    try:
        return int(env.get(name, default))
    except (TypeError, ValueError):
        return default


def enabled_sources(env=None, db_path=None):
    """FLIGHTAGG_SOURCES (csv). Default 'serpapi,amadeus' when SERPAPI_KEY or AMADEUS_KEY/SECRET
    is set, else 'demo'. serpapi needs SERPAPI_KEY (tuned by SERPAPI_MAX_DATES / SERPAPI_CACHE_MINUTES /
    SERPAPI_MONTHLY_LIMIT; cache + usage counters live in db_path, in memory if None);
    amadeus needs AMADEUS_KEY/SECRET."""
    env = os.environ if env is None else env
    has_amadeus = bool(env.get("AMADEUS_KEY") and env.get("AMADEUS_SECRET"))
    default = "serpapi,amadeus" if env.get("SERPAPI_KEY") or has_amadeus else "demo"
    names = [n.strip() for n in env.get("FLIGHTAGG_SOURCES", default).split(",") if n.strip()]
    out = []
    if "demo" in names:
        out.append(DemoSource())
    if "serpapi" in names and env.get("SERPAPI_KEY"):
        out.append(SerpApiSource(
            env["SERPAPI_KEY"], max_dates=_int(env, "SERPAPI_MAX_DATES", 1),
            cache_minutes=_int(env, "SERPAPI_CACHE_MINUTES", 360),
            monthly_limit=_int(env, "SERPAPI_MONTHLY_LIMIT", 90), store=ApiStore(db_path)))
    if "amadeus" in names and has_amadeus:
        out.append(AmadeusSource(env["AMADEUS_KEY"], env["AMADEUS_SECRET"]))
    return out
