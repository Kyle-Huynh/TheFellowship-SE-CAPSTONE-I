"""SerpAPI Google Flights adapter: real fares from a free API (~100 searches/month).

One search call per (origin, dest, date, cabin, passengers); legs are searched
one-way. Quota protection: responses are cached for SERPAPI_CACHE_MINUTES and a
hard monthly call limit (SERPAPI_MONTHLY_LIMIT) refuses further calls.
"""
import hashlib
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from .. import airlines
from ..db import ApiStore
from ..models import RawFlight
from .base import FlightSource, SourceError
from .base import urlopen as base_urlopen

log = logging.getLogger(__name__)

ENDPOINT = "https://serpapi.com/search.json"
TRAVEL_CLASS = {"economy": 1, "premium": 2, "business": 3, "first": 4}
_NO_RESULTS = re.compile(r"returned any results", re.I)
_POLICY = (("carry_on", re.compile(r"carry-?on", re.I)),
           ("cancellation", re.compile(r"cancel|refund", re.I)),
           ("pets", re.compile(r"\bpets?\b", re.I)))


def _ts(text):
    """'YYYY-MM-DD HH:MM' (local airport time) -> unix ts, local time encoded as UTC."""
    return int(datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp())


def _policies(strings):
    """Best-effort carry-on/cancellation/pet text from free-form extension strings."""
    out = {}
    for text in strings:
        for field, pat in _POLICY:
            if field not in out and isinstance(text, str) and pat.search(text):
                out[field] = text.strip()
    return out


def _https(url):
    url = airlines.safe_http_url(url)
    return url if url and url.startswith("https://") else None


def parse_itinerary(it, cabin, url, passengers=1):
    """Map one best_flights/other_flights entry to a RawFlight (raises on malformed input).

    `url` is the Google Flights page, used only when the airline's own site is unknown.
    """
    segs = it["flights"]
    first, last = segs[0], segs[-1]
    # SerpAPI gives local airport times with no timezone: d_ts/a_ts are for display only,
    # the real trip length is total_duration (minutes).
    d_ts = _ts(first["departure_airport"]["time"])
    a_ts = _ts(last["arrival_airport"]["time"])
    if a_ts <= d_ts and it.get("total_duration"):  # local clocks can't show date-line crossings
        a_ts = d_ts + int(it["total_duration"]) * 60
    nums = [re.sub(r"\s+", "", str(s.get("flight_number") or "")) for s in segs]
    flight_num = "/".join(n for n in nums if n)[:40]
    stops = len(it["layovers"]) if it.get("layovers") else len(segs) - 1
    exts = list(it.get("extensions") or []) + [e for s in segs for e in s.get("extensions") or []]
    origin, dest = first["departure_airport"]["id"], last["arrival_airport"]["id"]
    iata = airlines.resolve_iata(flight_num, first["airline"])
    day = datetime.fromtimestamp(d_ts, timezone.utc).date().isoformat()
    return RawFlight(
        flight_num=flight_num, airline=str(first["airline"]), origin=origin, dest=dest,
        # SerpAPI's price is the total for all adults (checked live); the app stores and shows per traveler
        d_ts=d_ts, a_ts=a_ts, price=round(float(it["price"]) / max(1, passengers), 2), currency="USD",
        stops=stops, cabin=cabin, website="serpapi", duration_min=it.get("total_duration"),
        url=airlines.booking_url(iata, origin, dest, day, passengers) or url,
        airline_logo=_https(first.get("airline_logo") or it.get("airline_logo")),
        booking_token=str(it["booking_token"]) if it.get("booking_token") else None, **_policies(exts))


def parse_response(data, cabin, origin, dest, day, passengers=1):
    """Parse a SerpAPI google_flights payload; malformed itineraries are skipped.

    price_insights.price_history is route-level (not per flight), so it does not
    fit RawFlight.history and is ignored.
    """
    url = (data.get("search_metadata") or {}).get("google_flights_url") or (
        "https://www.google.com/travel/flights?q=" +
        urllib.parse.quote(f"Flights to {dest} from {origin} on {day}"))
    out = []
    for it in list(data.get("best_flights") or []) + list(data.get("other_flights") or []):
        try:
            out.append(parse_itinerary(it, cabin, url, passengers))
        except (KeyError, IndexError, TypeError, ValueError):
            log.info("serpapi: skipped malformed itinerary")
    return out


def parse_booking_options(data):
    """SerpAPI booking_options -> [{provider, price, url, method, post_data}] (https targets only).

    One-way searches use `together`; `departing` is the same shape for split bookings.
    """
    out = []
    for opt in data.get("booking_options") or []:
        leg = opt.get("together") or opt.get("departing") if isinstance(opt, dict) else None
        if not isinstance(leg, dict):
            continue
        req = leg.get("booking_request") or {}
        post = req.get("post_data") if isinstance(req, dict) else None
        provider = str(leg.get("book_with") or "").strip()
        if not provider:
            continue
        try:
            price = float(leg["price"]) if leg.get("price") is not None else None
        except (TypeError, ValueError):
            price = None
        out.append({"provider": provider[:80], "price": price, "url": _https(req.get("url") if isinstance(req, dict) else None),
                    "method": "POST" if post else "GET", "post_data": str(post)[:8000] if post else None})
    return out[:12]


def _trim(data):
    """Keep only what parsing needs (small cache rows, nothing request-specific)."""
    return {"search_metadata": {"google_flights_url": (data.get("search_metadata") or {}).get("google_flights_url")},
            "best_flights": data.get("best_flights") or [], "other_flights": data.get("other_flights") or []}


class SerpApiSource(FlightSource):
    name = "serpapi"

    def __init__(self, api_key, *, max_dates=1, cache_minutes=360, monthly_limit=90,
                 store=None, opener=None, clock=time.time, timeout=15):
        self.api_key = api_key
        self.max_dates = max(1, int(max_dates))
        self.cache_seconds = max(0, cache_minutes) * 60
        self.monthly_limit = monthly_limit
        self.store = store or ApiStore()
        self.opener, self.clock, self.timeout = opener, clock, timeout
        self.booking_timeout, self.booking_retry_after = max(timeout, 45), 120  # booking lookups are slow (>15 s seen)
        self._booking_failed = {}  # cache key -> (ts, message): a failed lookup is not retried at once (each try is metered)

    def _ym(self):
        return time.strftime("%Y-%m", time.gmtime(self.clock()))

    budget = 30.0  # seconds; Google Flights via SerpAPI is slow

    def quota_exhausted(self):
        return self.store.usage(self.name, self._ym()) >= self.monthly_limit

    def _scrub(self, text):
        return str(text).replace(self.api_key, "***")[:200]

    def _request(self, params, timeout=None, bill_failures=False):
        """One HTTP call -> parsed JSON dict. Counts toward the quota once a response arrives
        (bill_failures: also when the call times out or the network drops, because SerpAPI may still have run it)."""
        url = ENDPOINT + "?" + urllib.parse.urlencode({**params, "api_key": self.api_key})
        opener = self.opener or base_urlopen
        try:
            with opener(urllib.request.Request(url), timeout=timeout or self.timeout) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            self.store.usage_incr(self.name, self._ym())
            try:
                msg = json.loads(e.read()).get("error", "")
            except Exception:
                msg = ""
            if _NO_RESULTS.search(msg):
                return {}
            if e.code in (401, 403):
                raise SourceError(f"serpapi rejected the API key (HTTP {e.code})", permanent=True) from None
            if e.code == 429:
                raise SourceError("serpapi rate limit or plan quota exceeded (HTTP 429)", permanent=True) from None
            raise SourceError(f"serpapi HTTP {e.code} {self._scrub(msg)}".strip(),
                              permanent=400 <= e.code < 500) from None
        except urllib.error.URLError as e:
            if bill_failures:
                self.store.usage_incr(self.name, self._ym())
            raise SourceError(f"serpapi network error: {self._scrub(e.reason)}") from None
        except OSError as e:  # includes socket timeouts
            if bill_failures:
                self.store.usage_incr(self.name, self._ym())
            raise SourceError(f"serpapi request failed: {self._scrub(type(e).__name__)}") from None
        self.store.usage_incr(self.name, self._ym())
        try:
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            raise SourceError("serpapi returned invalid JSON") from None
        err = data.get("error")
        if err:
            if _NO_RESULTS.search(str(err)):
                return {}
            raise SourceError(f"serpapi error: {self._scrub(err)}", permanent=True)
        return data

    def _day(self, q, day):
        key = f"{q.origin}|{q.dest}|{day}|{q.cabin}|{q.passengers}"
        now = self.clock()
        if self.cache_seconds:
            hit = self.store.cache_get(self.name, key, self.cache_seconds, now)
            if hit is not None:
                return json.loads(hit)
        if self.quota_exhausted():
            raise SourceError("serpapi monthly quota guard reached", permanent=True)
        data = _trim(self._request({
            "engine": "google_flights", "departure_id": q.origin, "arrival_id": q.dest,
            "outbound_date": day.isoformat(), "type": 2, "currency": "USD",
            "adults": q.passengers, "travel_class": TRAVEL_CLASS[q.cabin], "hl": "en"}))
        if self.cache_seconds:
            self.store.cache_put(self.name, key, json.dumps(data), now)
        return data

    def booking_options(self, *, origin, dest, day, cabin, passengers, token):
        """Exact booking offers for one itinerary (its booking_token). One metered call, cached.

        Raises SourceError when the quota guard is hit or the call fails; the key never leaves this class.
        """
        key = f"booking|{hashlib.sha256(token.encode()).hexdigest()[:32]}|{origin}|{dest}|{day}|{cabin}|{passengers}"
        ttl = min(self.cache_seconds, 3600)
        now = self.clock()
        if ttl:
            hit = self.store.cache_get(self.name, key, ttl, now)
            if hit is not None:
                return json.loads(hit)
        failed = self._booking_failed.get(key)
        if failed and now - failed[0] < self.booking_retry_after:
            raise SourceError(failed[1])
        if self.quota_exhausted():
            raise SourceError("serpapi monthly quota guard reached", permanent=True)
        try:
            data = self._request({
                "engine": "google_flights", "departure_id": origin, "arrival_id": dest,
                "outbound_date": day, "type": 2, "currency": "USD", "adults": passengers,
                "travel_class": TRAVEL_CLASS[cabin], "hl": "en", "booking_token": token},
                timeout=self.booking_timeout, bill_failures=True)
        except SourceError as e:
            if len(self._booking_failed) > 200:
                self._booking_failed.clear()
            self._booking_failed[key] = (now, str(e))
            raise
        options = parse_booking_options(data)
        if ttl and options:
            self.store.cache_put(self.name, key, json.dumps(options), now)
        return options

    def search(self, q):
        out = []
        for day in q.dates(cap=self.max_dates):
            try:
                data = self._day(q, day)
            except SourceError:
                if out:  # keep earlier days' fares
                    break
                raise
            out.extend(parse_response(data, q.cabin, q.origin, q.dest, day, q.passengers))
        return out
