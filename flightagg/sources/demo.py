"""Deterministic, offline synthetic flights.

Schedules are seeded by route+date; prices drift by hour bucket, so repeated
searches over time show believable price movement.
"""
import random
import time
from datetime import datetime, timezone

from .. import airlines
from ..models import RawFlight
from .base import FlightSource

_STD = {"carry_on": "1 carry-on bag included", "cancellation": "Free cancellation within 24 hours",
        "pets": "Small pets allowed in cabin"}
_STRICT = {"carry_on": "Carry-on bag costs extra", "cancellation": "Non-refundable", "pets": "No pets"}
# code, name, slug, price factor, policy (None = policy not found)
AIRLINES = [
    ("SK", "Skyline Air", "skyline-air", 1.00, _STD),
    ("MD", "Meridian Airways", "meridian-airways", 1.12, _STD),
    ("BH", "Blue Harbor", "blue-harbor", 0.88, _STRICT),
    ("AU", "Aurora Air", "aurora-air", 1.05, None),
    ("PN", "Pinnacle Airlines", "pinnacle-airlines", 1.20, _STD),
    ("CJ", "Coastal Jet", "coastal-jet", 0.85, _STRICT),
    ("NW", "Northwind", "northwind", 0.95, None),
    ("SR", "Sunrise Airways", "sunrise-airways", 1.02, _STD),
]
CABIN_FACTOR = {"economy": 1.0, "premium": 1.6, "business": 2.8, "first": 4.2}
HOUR = 3600


def _price(base, key, bucket):
    return round(base * (1 + random.Random(f"drift:{key}:{bucket}").uniform(-0.12, 0.12)), 2)


class DemoSource(FlightSource):
    name = "demo"

    def __init__(self, clock=time.time):
        self.clock = clock

    def search(self, q):
        pair = "-".join(sorted((q.origin, q.dest)))
        minutes = random.Random(f"route:{pair}").randint(90, 720)
        now = self.clock()
        bucket = int(now // HOUR)
        out = []
        for day in q.dates():
            rng = random.Random(f"day:{q.origin}:{q.dest}:{day}")
            for code, airline, slug, factor, policy in rng.sample(AIRLINES, 6):
                number = f"{code}{rng.randint(100, 999)}"
                stops = rng.choices((0, 1, 2), (5, 3, 2))[0]
                dep = datetime(day.year, day.month, day.day, rng.randint(5, 22),
                               rng.choice((0, 15, 30, 45)), tzinfo=timezone.utc)
                d_ts = int(dep.timestamp())
                a_ts = d_ts + (minutes + 90 * stops) * 60
                base = (60 + minutes * 0.35) * factor * CABIN_FACTOR[q.cabin] * (1 - 0.08 * stops)
                key = f"{number}:{q.origin}:{q.dest}:{d_ts}"
                history = tuple((now - k * 86400, _price(base, key, bucket - 24 * k))
                                for k in range(7, 0, -1))
                out.append(RawFlight(
                    flight_num=number, airline=airline, origin=q.origin, dest=q.dest,
                    d_ts=d_ts, a_ts=a_ts, price=_price(base, key, bucket), currency="USD",
                    stops=stops, cabin=q.cabin, url=f"https://www.{slug}.example.com/book/{number}",
                    history=history, airline_logo=airlines.logo_url(code), **(policy or {})))
        return out
