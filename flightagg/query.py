"""Search parameter parsing, filtering, sorting and JSON shaping."""
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from . import airlines, airports, fx
from .models import CABINS, SearchQuery

SORTS = ("price", "stops", "airline", "duration", "best")


class BadRequest(ValueError):
    pass


@dataclass
class Params:
    q: SearchQuery
    return_q: SearchQuery | None
    currency: str
    sort: str
    desc: bool
    stops: int | None
    airlines: set
    max_price: float | None
    dep_after: int | None
    dep_before: int | None


def _date(s, name):
    try:
        return date.fromisoformat(s)
    except (TypeError, ValueError):
        raise BadRequest(f"{name} must be YYYY-MM-DD")


def _int(args, name, default, lo, hi):
    try:
        v = int(args.get(name, default))
    except ValueError:
        raise BadRequest(f"{name} must be an integer")
    if not lo <= v <= hi:
        raise BadRequest(f"{name} must be between {lo} and {hi}")
    return v


def _minutes(s, name):
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", s or "")
    if not m:
        raise BadRequest(f"{name} must be HH:MM")
    return int(m[1]) * 60 + int(m[2])


def parse_search(args, today):
    try:
        origin = airports.require(args.get("origin"), "origin")
        dest = airports.require(args.get("dest"), "destination")
    except airports.AirportError as e:
        raise BadRequest(str(e))
    if origin == dest:
        raise BadRequest("Origin and destination must be different airports.")
    cabin = (args.get("cabin") or "economy").lower()
    if cabin not in CABINS:
        raise BadRequest(f"cabin must be one of {', '.join(CABINS)}")
    passengers = _int(args, "passengers", 1, 1, 9)
    flex = _int(args, "flex_days", 0, 0, 7)
    trip = args.get("trip_type", "oneway")
    if trip not in ("oneway", "round"):
        raise BadRequest("trip_type must be oneway or round")

    if args.get("date"):
        day = _date(args["date"], "date")
        if day < today:
            raise BadRequest("The departure date is in the past.")
        d0, d1 = max(day - timedelta(days=flex), today), day + timedelta(days=flex)
    else:
        day, d0, d1 = None, today, today + timedelta(days=13)
    q = SearchQuery(origin, dest, d0, d1, cabin, passengers, day)

    return_q = None
    if trip == "round":
        if not args.get("return_date"):
            raise BadRequest("Choose a return date for a round trip.")
        back = _date(args["return_date"], "return_date")
        if back < (day or today):
            raise BadRequest("The return date is before the departure date.")
        return_q = SearchQuery(dest, origin, max(back - timedelta(days=flex), d0), back + timedelta(days=flex),
                               cabin, passengers, back)

    currency = (args.get("currency") or "USD").upper()
    if currency not in fx.RATES:
        raise BadRequest(f"currency must be one of {', '.join(fx.RATES)}")
    sort = args.get("sort", "price")
    if sort not in SORTS:
        raise BadRequest(f"sort must be one of {', '.join(SORTS)}")
    order = args.get("order", "asc")
    if order not in ("asc", "desc"):
        raise BadRequest("order must be asc or desc")
    stops = args.get("stops", "any")
    if stops not in ("any", "0", "1", "2"):
        raise BadRequest("stops must be any, 0, 1 or 2")
    try:
        max_price = float(args["max_price"]) if args.get("max_price") else None
    except ValueError:
        raise BadRequest("max_price must be a number")
    return Params(
        q, return_q, currency, sort, order == "desc",
        None if stops == "any" else int(stops),
        {a.strip().casefold() for a in (args.get("airlines") or "").split(",") if a.strip()},
        max_price,
        _minutes(args["dep_after"], "dep_after") if args.get("dep_after") else None,
        _minutes(args["dep_before"], "dep_before") if args.get("dep_before") else None)


def _dep_minutes(f):
    d = datetime.fromtimestamp(f["d_ts"], timezone.utc)
    return d.hour * 60 + d.minute


def apply_filters(flights, p):
    out = []
    for f in flights:
        if p.stops is not None and f["stops"] > p.stops:
            continue
        if p.airlines and f["airline"].casefold() not in p.airlines:
            continue
        if p.max_price is not None and fx.convert(f["price_cents"] / 100, "USD", p.currency) > p.max_price:
            continue
        m = _dep_minutes(f)
        if (p.dep_after is not None and m < p.dep_after) or (p.dep_before is not None and m > p.dep_before):
            continue
        out.append(f)
    return out


def _duration(f):
    return f.get("duration_min") or (f["a_ts"] - f["d_ts"]) // 60


def sort_flights(flights, sort, desc):
    keys = {
        "price": lambda f: f["price_cents"],
        "stops": lambda f: (f["stops"], f["price_cents"]),
        "airline": lambda f: (f["airline"].casefold(), f["price_cents"]),
        "duration": lambda f: (_duration(f), f["price_cents"]),
        "best": lambda f: f["price_cents"] / 100 + _duration(f) * 0.5 + f["stops"] * 40,
    }
    return sorted(flights, key=lambda f: (keys[sort](f), f["flight_id"]), reverse=desc)


def site_url(f, passengers=1, iata=None):
    """Where 'go to provider' lands: the stored link if it is a real http(s) page that is not a Google
    search, else the airline's own site, else whatever safe link we have (or '')."""
    stored = airlines.safe_http_url(f.get("url"))
    if stored and "google." not in stored.split("/")[2]:
        return stored
    iata = iata or airlines.resolve_iata(f["flight_num"], f["airline"])
    day = datetime.fromtimestamp(f["d_ts"], timezone.utc).date().isoformat()
    return airlines.booking_url(iata, f["origin"], f["dest"], day, passengers) or stored or ""


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M")


def flight_json(f, currency="USD", passengers=1):
    price = round(fx.convert(f["price_cents"] / 100, "USD", currency), 2)
    iata = airlines.resolve_iata(f["flight_num"], f["airline"])
    stored_logo = f.get("airline_logo")
    return {
        "flight_id": f["flight_id"], "flight_num": f["flight_num"], "airline": f["airline"],
        "origin": f["origin"], "dest": f["dest"],
        "departure_ts": f["d_ts"], "arrival_ts": f["a_ts"],
        "departure": iso(f["d_ts"]), "arrival": iso(f["a_ts"]), "duration_min": _duration(f),
        "stops": f["stops"], "cabin": f["cabin"],
        "price": price, "total_price": round(price * passengers, 2), "currency": currency,
        "website": f.get("website", ""), "url": site_url(f, passengers, iata),
        "airline_iata": iata,
        "airline_logo": stored_logo if stored_logo and stored_logo.startswith("https://") else airlines.logo_url(iata),
        "booking_available": bool(f.get("booking_token")),
        "carry_on": f["carry_on"], "cancellation": f["cancellation"], "pets": f["pets"],
        "policy_unavailable": not (f["carry_on"] or f["cancellation"] or f["pets"]),
    }
