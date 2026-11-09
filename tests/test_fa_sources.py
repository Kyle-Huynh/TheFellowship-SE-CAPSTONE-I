import socket
from datetime import date

import pytest

from fa_helpers import NOW
from flightagg import fx
from flightagg.mailer import Mailer
from flightagg.models import SearchQuery, validate_raw
from flightagg.sources import enabled_sources
from flightagg.sources.amadeus import AmadeusSource, parse_offer
from flightagg.sources.base import SourceError
from flightagg.sources.demo import DemoSource

Q = SearchQuery("JFK", "LAX", date(2026, 11, 13), date(2026, 11, 14))


def test_demo_is_deterministic_and_offline(monkeypatch):
    def no_net(*a, **k):
        raise AssertionError("network used")
    monkeypatch.setattr(socket, "socket", no_net)
    a = DemoSource(clock=lambda: NOW).search(Q)
    b = DemoSource(clock=lambda: NOW).search(Q)
    assert a == b and len(a) == 12  # 6 airlines x 2 days


def test_demo_flights_are_valid_and_varied():
    flights = DemoSource(clock=lambda: NOW).search(Q)
    assert all(validate_raw(f) is None for f in flights)
    assert {f.stops for f in flights} <= {0, 1, 2}
    assert all(f.url.startswith("https://www.") and f.url.endswith(f.flight_num) for f in flights)
    assert len({f.airline for f in flights}) >= 4


def test_demo_some_airlines_have_no_policy():
    flights = DemoSource(clock=lambda: NOW).search(SearchQuery("JFK", "LAX", date(2026, 11, 13), date(2026, 11, 20)))
    assert any(f.carry_on is None and f.cancellation is None and f.pets is None for f in flights)
    assert any(f.carry_on for f in flights)


def test_demo_prices_drift_by_hour_but_schedule_is_stable():
    a = DemoSource(clock=lambda: NOW).search(Q)
    b = DemoSource(clock=lambda: NOW + 7200).search(Q)
    assert [(f.flight_num, f.d_ts) for f in a] == [(f.flight_num, f.d_ts) for f in b]
    assert [f.price for f in a] != [f.price for f in b]


def test_demo_cabin_pricing():
    eco = DemoSource(clock=lambda: NOW).search(Q)
    biz = DemoSource(clock=lambda: NOW).search(SearchQuery("JFK", "LAX", Q.date_from, Q.date_to, "business"))
    assert sum(f.price for f in biz) > 2 * sum(f.price for f in eco)


def test_enabled_sources_env():
    assert [s.name for s in enabled_sources({})] == ["demo"]
    keys = {"AMADEUS_KEY": "k", "AMADEUS_SECRET": "s"}
    assert [s.name for s in enabled_sources(keys)] == ["amadeus"]  # real keys present -> demo off by default
    assert [s.name for s in enabled_sources({**keys, "FLIGHTAGG_SOURCES": "demo,amadeus"})] == ["demo", "amadeus"]
    assert [s.name for s in enabled_sources({**keys, "FLIGHTAGG_SOURCES": "amadeus"})] == ["amadeus"]


OFFER = {
    "validatingAirlineCodes": ["XY"],
    "itineraries": [{"segments": [
        {"carrierCode": "XY", "number": "12", "departure": {"iataCode": "JFK", "at": "2026-11-13T09:30:00"},
         "arrival": {"iataCode": "ORD", "at": "2026-11-13T11:00:00"}},
        {"carrierCode": "XY", "number": "99", "departure": {"iataCode": "ORD", "at": "2026-11-13T12:30:00"},
         "arrival": {"iataCode": "LAX", "at": "2026-11-13T15:00:00"}}]}],
    "price": {"grandTotal": "321.50", "currency": "EUR"},
}


def test_amadeus_parse_offer():
    r = parse_offer(OFFER, {"XY": "Xylo Air"})
    assert (r.flight_num, r.airline, r.origin, r.dest, r.stops) == ("XY12", "Xylo Air", "JFK", "LAX", 1)
    assert r.price == 321.5 and r.currency == "EUR" and validate_raw(r) is None


def test_amadeus_search_uses_api_and_skips_malformed(monkeypatch):
    src = AmadeusSource("k", "s")
    monkeypatch.setattr(src, "_call", lambda path, data=None, headers=None: (
        {"access_token": "t"} if "oauth2" in path else
        {"data": [OFFER, {"broken": 1}], "dictionaries": {"carriers": {"XY": "Xylo Air"}}}))
    out = src.search(Q)
    assert len(out) == 2 and out[0].airline == "Xylo Air"  # one valid offer per queried day


def test_amadeus_http_failure_is_source_error(monkeypatch):
    import urllib.error
    import urllib.request

    def boom(*a, **k):
        raise urllib.error.URLError("offline")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(SourceError):
        AmadeusSource("k", "s").search(Q)


def test_fx():
    assert fx.convert(100, "USD", "USD") == 100
    assert fx.convert(92, "EUR", "USD") == pytest.approx(100)
    with pytest.raises(ValueError):
        fx.convert(1, "XXX", "USD")
    assert "estimate" in fx.DISCLAIMER


def test_mailer_falls_back_to_outbox(tmp_path, capsys):
    out = tmp_path / "outbox.log"
    Mailer(env={}, outbox=str(out)).send("a@b.com", "Hello", "Body text")
    text = out.read_text(encoding="utf-8")
    assert "to=a@b.com" in text and "Body text" in text
    assert "[mail]" in capsys.readouterr().out


def test_mailer_uses_smtp_when_configured(monkeypatch):
    import smtplib
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            sent.append(("connect", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            sent.append("tls")

        def login(self, u, p):
            sent.append(("login", u, p))

        def send_message(self, m):
            sent.append(("msg", m["To"], m["Subject"]))

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    Mailer(env={"SMTP_HOST": "smtp.test", "SMTP_USER": "u", "SMTP_PASS": "p"}).send("a@b.com", "Hi", "x")
    assert sent == [("connect", "smtp.test", 587), "tls", ("login", "u", "p"), ("msg", "a@b.com", "Hi")]


def test_load_dotenv_sets_missing_vars_only(tmp_path, monkeypatch):
    from flightagg.__main__ import load_dotenv
    f = tmp_path / ".env"
    f.write_text('# c\nFA_TEST_A=one\nFA_TEST_B="two"\nFA_TEST_C=\n')
    monkeypatch.setenv("FA_TEST_A", "already")
    monkeypatch.delenv("FA_TEST_B", raising=False)
    load_dotenv(str(f))
    assert __import__("os").environ["FA_TEST_A"] == "already"
    assert __import__("os").environ["FA_TEST_B"] == "two"
    load_dotenv(str(tmp_path / "missing.env"))  # no file: no crash
    monkeypatch.delenv("FA_TEST_B")
    monkeypatch.delenv("FA_TEST_C", raising=False)
