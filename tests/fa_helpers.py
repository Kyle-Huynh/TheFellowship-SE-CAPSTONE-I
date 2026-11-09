"""Shared fakes for the flightagg tests."""
from dataclasses import replace
from datetime import datetime, timezone

from flightagg.models import RawFlight
from flightagg.sources.base import FlightSource

MIDNIGHT = datetime(2026, 11, 8, tzinfo=timezone.utc).timestamp()
NOW = MIDNIGHT + 12 * 3600  # 2026-11-08 12:00 UTC
FLIGHT_DAY = "2026-11-13"  # five days after NOW


def ts(day_offset, hour, minute=0):
    return int(MIDNIGHT + day_offset * 86400 + hour * 3600 + minute * 60)


def raw(**kw):
    base = dict(flight_num="XX100", airline="Test Air", origin="JFK", dest="LAX",
                d_ts=ts(5, 9), a_ts=ts(5, 15), price=200.0, url="https://test-air.example/XX100",
                carry_on="1 bag", cancellation="Free for 24h", pets="No pets")
    base.update(kw)
    return RawFlight(**base)


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class FakeMailer:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, body):
        self.sent.append({"to": to, "subject": subject, "body": body})


class FakeSource(FlightSource):
    """result: list of RawFlight (copied per call) or callable(q) -> list. error: exception to raise.
    fail_first: raise `error` that many times, then succeed."""

    def __init__(self, name="fake", result=(), error=None, fail_first=None, delay=0):
        self.name, self.result, self.error, self.fail_first, self.delay = name, result, error, fail_first, delay
        self.calls = 0

    def search(self, q):
        import time
        self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        if self.error and (self.fail_first is None or self.calls <= self.fail_first):
            raise self.error
        res = self.result(q) if callable(self.result) else self.result
        return [replace(r) if isinstance(r, RawFlight) else r for r in res]


def signup(client, email="user@example.com", password="password-1"):
    r = client.post("/api/register", json={"email": email, "password": password, "name": "U"})
    assert r.status_code == 201, r.get_json()
    return r


def login(client, email, password):
    return client.post("/api/login", json={"email": email, "password": password})
