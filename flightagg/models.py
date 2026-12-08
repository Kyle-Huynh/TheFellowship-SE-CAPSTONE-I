"""Data shapes shared by sources, collector and API."""
import math
from dataclasses import dataclass
from datetime import date, timedelta

CABINS = ("economy", "premium", "business", "first")


@dataclass
class RawFlight:
    flight_num: str
    airline: str
    origin: str
    dest: str
    d_ts: int  # unix ts; local airport time encoded as if UTC (no tz data)
    a_ts: int
    price: float
    currency: str = "USD"
    stops: int = 0
    cabin: str = "economy"
    url: str = ""
    carry_on: str | None = None
    cancellation: str | None = None
    pets: str | None = None
    website: str = ""
    history: tuple = ()  # optional ((ts, price), ...) backfill for new flights
    airline_logo: str | None = None  # https URL from the source; the API derives one from the IATA code otherwise
    booking_token: str | None = None  # source token for the lazy exact-booking lookup (serpapi)
    duration_min: int | None = None  # real trip length; d_ts/a_ts are local clocks and cannot give it


@dataclass(frozen=True)
class SearchQuery:
    origin: str
    dest: str
    date_from: date
    date_to: date
    cabin: str = "economy"
    passengers: int = 1
    prefer: date | None = None  # the date the user picked inside a flexible window

    def dates(self, cap=15):
        """Dates to search: earliest first, or the picked date and then its nearest neighbours."""
        n = (self.date_to - self.date_from).days + 1
        if not self.prefer:
            n = min(n, cap)  # open-ended saved ranges can be huge: never build more than needed
        days = [self.date_from + timedelta(days=i) for i in range(max(n, 0))]
        if self.prefer:
            days.sort(key=lambda d: abs(d - self.prefer))
        return days[:cap]


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def validate_raw(r):
    """Return None if the record is usable, else a short rejection reason."""
    try:
        if not isinstance(r, RawFlight):
            return "not a RawFlight"
        if not str(r.airline or "").strip():
            return "missing airline"
        if not str(r.flight_num or "").strip():
            return "missing flight number"
        if not str(r.origin or "").strip() or not str(r.dest or "").strip():
            return "missing route"
        if not (_num(r.d_ts) and r.d_ts > 0 and _num(r.a_ts) and r.a_ts > 0):
            return "missing times"
        if r.a_ts <= r.d_ts:
            return "arrival not after departure"
        if not (_num(r.price) and r.price > 0):
            return "invalid price"
        if not (isinstance(r.stops, int) and not isinstance(r.stops, bool) and r.stops >= 0):
            return "invalid stops"
        if str(r.cabin).lower() not in CABINS:
            return "invalid cabin"
    except Exception as e:  # malformed object: drop, never crash a search
        return f"malformed: {e}"
    return None
