import io
import json
import socket
import urllib.error
import urllib.parse
from datetime import date
from pathlib import Path

import pytest

from fa_helpers import NOW, FakeSource, raw
from flightagg import __main__ as cli
from flightagg.collector import search_all
from flightagg.db import ApiStore, connect
from flightagg.models import SearchQuery, validate_raw
from flightagg.refresher import Refresher
from flightagg.sources import enabled_sources
from flightagg.sources.base import SourceError
from flightagg.sources.serpapi import SerpApiSource, parse_response

KEY = "sekrit-key-123456"
FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "serpapi_google_flights.json").read_text())
DAY = date(2026, 12, 20)
Q = SearchQuery("JFK", "LHR", DAY, DAY)
NO_RESULTS = {"error": "Google Flights hasn't returned any results for this query."}


class FakeResp:
    def __init__(self, body):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Opener:
    """Fake urlopen: replays `responses` (dict/bytes -> 200, Exception -> raised), records requests."""

    def __init__(self, *responses):
        self.responses, self.requests = list(responses) or [FIXTURE], []

    def __call__(self, req, timeout=None, **_):
        self.requests.append(req.full_url)
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(r, Exception):
            raise r
        return FakeResp(r)

    @property
    def calls(self):
        return len(self.requests)


def http_error(code, body=None):
    fp = io.BytesIO(json.dumps(body).encode() if body is not None else b"")
    return urllib.error.HTTPError(f"https://serpapi.com/search.json?api_key={KEY}", code, "x", {}, fp)


def source(opener=None, **kw):
    kw.setdefault("clock", lambda: NOW)
    return SerpApiSource(KEY, opener=opener or Opener(), **kw)


# ---- parsing ----------------------------------------------------------------

def test_parse_fixture():
    flights = parse_response(FIXTURE, "economy", "JFK", "LHR", DAY)
    assert [f.flight_num for f in flights] == ["BA178", "EI104/EI154", "LH401/LH902"]  # price-less VS 4 skipped
    assert all(validate_raw(f) is None for f in flights)
    nonstop, onestop, other = flights
    assert (nonstop.airline, nonstop.origin, nonstop.dest, nonstop.stops, nonstop.price) == \
        ("British Airways", "JFK", "LHR", 0, 612.0)
    assert nonstop.currency == "USD" and nonstop.website == "serpapi" and nonstop.cabin == "economy"
    assert (nonstop.d_ts, nonstop.a_ts) == (1797793200, 1797836400)  # 2026-12-20 19:00 / 12-21 07:00 as UTC
    assert (onestop.airline, onestop.origin, onestop.dest, onestop.stops, onestop.price) == \
        ("Aer Lingus", "JFK", "LHR", 1, 489.0)
    assert onestop.a_ts - onestop.d_ts == 14 * 3600 + 55 * 60  # JFK 18:30 -> LHR 09:25 (+1 day), local clocks
    assert (other.airline, other.stops) == ("Lufthansa", 1)


def test_parse_url_is_the_airline_site():
    flights = parse_response(FIXTURE, "economy", "JFK", "LHR", DAY)
    assert [f.url for f in flights] == ["https://www.britishairways.com", "https://www.aerlingus.com",
                                        "https://www.lufthansa.com"]


def test_parse_url_falls_back_to_google_for_unknown_airline():
    it = json.loads(json.dumps(FIXTURE["best_flights"][0]))
    it["flights"][0].update(flight_number="1234", airline="Mystery Air")
    url = FIXTURE["search_metadata"]["google_flights_url"]
    assert parse_response({"best_flights": [it], "search_metadata": {"google_flights_url": url}},
                          "economy", "JFK", "LHR", DAY)[0].url == url
    bare = parse_response({"best_flights": [it]}, "economy", "JFK", "LHR", DAY)[0].url
    assert bare == "https://www.google.com/travel/flights?q=Flights%20to%20LHR%20from%20JFK%20on%202026-12-20"


def test_parse_deeplink_uses_route_date_and_passengers():
    it = json.loads(json.dumps(FIXTURE["best_flights"][0]))
    it["flights"][0].update(flight_number="UA 900", airline="United")
    url = parse_response({"best_flights": [it]}, "economy", "JFK", "LHR", DAY, passengers=3)[0].url
    assert url.startswith("https://www.united.com/") and "f=JFK" in url and "t=LHR" in url
    assert "d=2026-12-20" in url and "px=3" in url


def test_parse_logo_and_booking_token():
    flights = parse_response(FIXTURE, "economy", "JFK", "LHR", DAY)
    assert flights[0].airline_logo == "https://www.gstatic.com/flights/airline_logos/70px/BA.png"
    assert all(f.booking_token for f in flights)
    it = json.loads(json.dumps(FIXTURE["best_flights"][0]))
    it["flights"][0]["airline_logo"] = "javascript:alert(1)"
    it["airline_logo"] = "http://insecure.example/x.png"
    del it["booking_token"]
    f = parse_response({"best_flights": [it]}, "economy", "JFK", "LHR", DAY)[0]
    assert f.airline_logo is None and f.booking_token is None


def test_parse_policies_best_effort_and_no_history():
    nonstop, onestop, _ = parse_response(FIXTURE, "economy", "JFK", "LHR", DAY)
    assert nonstop.carry_on == "Carry-on baggage included"
    assert nonstop.cancellation.startswith("Free cancellation")
    assert nonstop.pets is None
    assert (onestop.carry_on, onestop.cancellation, onestop.pets) == (None, None, None)  # -> "policy unavailable"
    assert all(f.history == () for f in (nonstop, onestop))  # price_history is route-level, not per flight


def test_stops_fallback_and_malformed_itineraries_skipped():
    two_seg = json.loads(json.dumps(FIXTURE["best_flights"][1]))
    del two_seg["layovers"]
    data = {"best_flights": [two_seg, {"flights": [], "price": 5}, {"price": 5}, "junk"], "other_flights": None}
    flights = parse_response(data, "business", "JFK", "LHR", DAY)
    assert len(flights) == 1 and flights[0].stops == 1 and flights[0].cabin == "business"


def test_flight_number_capped():
    it = json.loads(json.dumps(FIXTURE["best_flights"][0]))
    seg = it["flights"][0]
    it["flights"] = [dict(seg, flight_number=f"ZZ {1000 + i}") for i in range(12)]
    assert len(parse_response({"best_flights": [it]}, "economy", "JFK", "LHR", DAY)[0].flight_num) <= 40


def test_arrival_before_departure_uses_total_duration():
    it = json.loads(json.dumps(FIXTURE["best_flights"][0]))
    it["flights"][0]["arrival_airport"]["time"] = "2026-12-20 07:00"  # date-line style local clocks
    f = parse_response({"best_flights": [it]}, "economy", "JFK", "LHR", DAY)[0]
    assert f.a_ts - f.d_ts == 420 * 60


# ---- request ------------------------------------------------------------------

def test_request_params():
    op = Opener()
    out = source(op).search(SearchQuery("JFK", "LHR", DAY, DAY, "business", 3))
    assert len(out) == 3 and op.calls == 1
    url = urllib.parse.urlsplit(op.requests[0])
    assert (url.scheme, url.netloc, url.path) == ("https", "serpapi.com", "/search.json")
    assert dict(urllib.parse.parse_qsl(url.query)) == {
        "engine": "google_flights", "departure_id": "JFK", "arrival_id": "LHR", "outbound_date": "2026-12-20",
        "type": "2", "currency": "USD", "adults": "3", "travel_class": "3", "hl": "en", "api_key": KEY}


@pytest.mark.parametrize("cabin,cls", [("economy", "1"), ("premium", "2"), ("business", "3"), ("first", "4")])
def test_travel_class_map(cabin, cls):
    op = Opener()
    source(op).search(SearchQuery("JFK", "LHR", DAY, DAY, cabin))
    assert f"travel_class={cls}" in op.requests[0]


# ---- errors ---------------------------------------------------------------------

@pytest.mark.parametrize("code", [401, 403, 429])
def test_auth_and_rate_statuses_are_permanent_source_errors(code):
    with pytest.raises(SourceError) as ei:
        source(Opener(http_error(code, {"error": f"bad key {KEY}"}))).search(Q)
    assert str(code) in str(ei.value) and ei.value.permanent and KEY not in str(ei.value)


def test_server_error_is_retryable_and_client_error_is_not():
    with pytest.raises(SourceError) as ei:
        source(Opener(http_error(503))).search(Q)
    assert not ei.value.permanent
    with pytest.raises(SourceError) as ei:
        source(Opener(http_error(400, {"error": "Missing query `q` parameter."}))).search(Q)
    assert ei.value.permanent and "Missing query" in str(ei.value)


def test_json_error_body():
    with pytest.raises(SourceError, match="Invalid API key") as ei:
        source(Opener({"error": f"Invalid API key {KEY}"})).search(Q)
    assert KEY not in str(ei.value)


def test_no_results_returns_empty_not_error():
    assert source(Opener(NO_RESULTS)).search(Q) == []
    assert source(Opener(http_error(400, NO_RESULTS))).search(Q) == []


@pytest.mark.parametrize("exc", [TimeoutError("timed out"), socket.timeout(),
                                 urllib.error.URLError(f"connection refused {KEY}"), OSError(f"boom {KEY}")])
def test_network_failures_are_source_errors_without_key(exc):
    with pytest.raises(SourceError) as ei:
        source(Opener(exc)).search(Q)
    assert KEY not in str(ei.value) and KEY not in repr(ei.value) and not ei.value.permanent
    assert ei.value.__cause__ is None and ei.value.__suppress_context__


def test_invalid_json_is_source_error():
    with pytest.raises(SourceError, match="invalid JSON"):
        source(Opener(b"<html>nope</html>")).search(Q)


def test_failed_network_call_does_not_use_quota():
    s = source(Opener(TimeoutError()))
    with pytest.raises(SourceError):
        s.search(Q)
    assert s.store.usage("serpapi", "2026-11") == 0


def test_key_never_logged_or_reported(conn, caplog):
    caplog.set_level("DEBUG")
    flights, status = search_all(conn, [source(Opener(http_error(429, {"error": KEY})))], Q, backoff=0)
    assert flights == [] and not status[0]["ok"] and "429" in status[0]["error"]
    assert KEY not in caplog.text and KEY not in json.dumps(status)


# ---- cache / quota ---------------------------------------------------------------

def test_cache_hit_skips_second_http_call():
    op = Opener()
    s = source(op)
    first, second = s.search(Q), s.search(Q)
    assert op.calls == 1 and [f.flight_num for f in first] == [f.flight_num for f in second]
    assert s.store.usage("serpapi", "2026-11") == 1  # cache hit not counted


def test_cache_key_covers_cabin_passengers_and_expires():
    clock = [NOW]
    op = Opener()
    s = source(op, clock=lambda: clock[0], cache_minutes=60)
    s.search(Q)
    s.search(SearchQuery("JFK", "LHR", DAY, DAY, "business"))
    s.search(SearchQuery("JFK", "LHR", DAY, DAY, "economy", 2))
    assert op.calls == 3
    clock[0] += 59 * 60
    s.search(Q)
    assert op.calls == 3
    clock[0] += 2 * 60
    s.search(Q)
    assert op.calls == 4


def test_cache_disabled_when_zero_minutes():
    op = Opener()
    s = source(op, cache_minutes=0)
    s.search(Q)
    s.search(Q)
    assert op.calls == 2


def test_empty_result_is_cached_too():
    op = Opener(NO_RESULTS)
    s = source(op)
    assert s.search(Q) == [] and s.search(Q) == [] and op.calls == 1


def test_cache_and_usage_persist_in_sqlite_across_instances(db_path):
    op = Opener()
    source(op, store=ApiStore(db_path)).search(Q)
    assert source(op, store=ApiStore(db_path)).search(Q) and op.calls == 1
    c = connect(db_path)
    assert c.execute("SELECT calls FROM api_usage WHERE source='serpapi'").fetchone()["calls"] == 1
    assert KEY not in c.execute("SELECT payload FROM api_cache").fetchone()["payload"]


def test_quota_guard_blocks_after_limit_and_resets_next_month():
    clock = [NOW]
    op = Opener()
    s = source(op, monthly_limit=2, clock=lambda: clock[0], cache_minutes=0)
    s.search(Q)
    assert not s.quota_exhausted()
    s.search(Q)
    assert s.quota_exhausted()
    with pytest.raises(SourceError, match="serpapi monthly quota guard reached") as ei:
        s.search(Q)
    assert op.calls == 2 and ei.value.permanent
    clock[0] += 31 * 86400  # next month
    assert not s.quota_exhausted()
    s.search(Q)
    assert op.calls == 3


def test_quota_guard_still_serves_cache_hits():
    op = Opener()
    s = source(op, monthly_limit=1)
    s.search(Q)
    assert s.quota_exhausted() and len(s.search(Q)) == 3 and op.calls == 1
    with pytest.raises(SourceError, match="quota guard"):
        s.search(SearchQuery("JFK", "CDG", DAY, DAY))


# ---- date cap / collector ----------------------------------------------------------

def test_single_date_cap_by_default():
    op = Opener()
    s = source(op)
    assert s.max_dates == 1
    s.search(SearchQuery("JFK", "LHR", DAY, date(2026, 12, 30)))
    assert op.calls == 1 and "outbound_date=2026-12-20" in op.requests[0]
    op2 = Opener()
    source(op2, max_dates=3).search(SearchQuery("JFK", "LHR", DAY, date(2026, 12, 30)))
    assert op2.calls == 3


def test_collector_caps_dates_for_sources_that_declare_max_dates(conn):
    seen = {}

    def spy(name, cap):
        def fn(q):
            seen[name] = (q.date_from, q.date_to)
            return []
        s = FakeSource(name, result=fn)
        s.max_dates = cap
        return s
    q = SearchQuery("JFK", "LAX", date(2026, 11, 13), date(2026, 11, 20))
    search_all(conn, [spy("capped", 2), spy("free", None)], q, backoff=0)
    assert seen["capped"] == (date(2026, 11, 13), date(2026, 11, 14))
    assert seen["free"] == (date(2026, 11, 13), date(2026, 11, 20))


def test_collector_does_not_retry_permanent_errors(conn):
    perm = FakeSource("perm", error=SourceError("nope", permanent=True))
    soft = FakeSource("soft", error=SourceError("flaky"))
    q = SearchQuery("JFK", "LAX", date(2026, 11, 13), date(2026, 11, 13))
    _, status = search_all(conn, [perm, soft], q, backoff=0)
    assert (perm.calls, soft.calls) == (1, 3)
    assert [s["error"] for s in status] == ["nope", "flaky"]


def test_end_to_end_through_collector(conn):
    flights, status = search_all(conn, [source()], Q, backoff=0, now=lambda: NOW)
    assert status == [{"name": "serpapi", "ok": True, "error": None, "count": 3, "dropped": 0}]
    assert sorted(f["price_cents"] for f in flights) == [48900, 53800, 61200]
    assert {f["website"] for f in flights} == {"serpapi"}
    again, _ = search_all(conn, [source()], Q, backoff=0, now=lambda: NOW + 10)
    assert len(again) == 3


# ---- registry / refresher / CLI --------------------------------------------------------

def test_registry_defaults_and_env_knobs():
    assert [s.name for s in enabled_sources({})] == ["demo"]
    assert [s.name for s in enabled_sources({"SERPAPI_KEY": "k"})] == ["serpapi"]
    both = {"SERPAPI_KEY": "k", "AMADEUS_KEY": "a", "AMADEUS_SECRET": "b"}
    assert [s.name for s in enabled_sources(both)] == ["serpapi", "amadeus"]
    assert [s.name for s in enabled_sources({"AMADEUS_KEY": "a", "AMADEUS_SECRET": "b"})] == ["amadeus"]
    assert [s.name for s in enabled_sources({**both, "FLIGHTAGG_SOURCES": "demo,serpapi"})] == ["demo", "serpapi"]
    assert [s.name for s in enabled_sources({"FLIGHTAGG_SOURCES": "serpapi"})] == []  # serpapi needs its key
    s = enabled_sources({"SERPAPI_KEY": "k", "SERPAPI_MAX_DATES": "3", "SERPAPI_CACHE_MINUTES": "5",
                         "SERPAPI_MONTHLY_LIMIT": "40"})[0]
    assert (s.max_dates, s.cache_seconds, s.monthly_limit) == (3, 300, 40)
    s = enabled_sources({"SERPAPI_KEY": "k", "SERPAPI_MAX_DATES": "junk"})[0]
    assert (s.max_dates, s.cache_seconds, s.monthly_limit) == (1, 360 * 60, 90)


def _saved_search(conn):
    conn.execute("INSERT INTO users(email, password_hash, created_ts) VALUES('u@x.com','h',0)")
    conn.execute("INSERT INTO saved_searches(user_id, origin, dest, max_price_cents, unsub_token, created_ts) "
                 "VALUES(1,'JFK','LHR',99999,'tok',0)")
    conn.commit()


def test_refresher_skips_quota_exhausted_sources(db_path, conn, mailer, clock):
    _saved_search(conn)
    op = Opener()
    s = source(op, monthly_limit=1, clock=clock)
    s.store.usage_incr("serpapi", "2026-11")
    assert s.quota_exhausted()
    opts = {"backoff": 0}
    Refresher(db_path, [s], mailer, "http://x", 720, clock=clock, collector_opts=opts).run_once()
    assert op.calls == 0
    demo = FakeSource("demo", result=[raw(origin="JFK", dest="LHR")])
    Refresher(db_path, [s, demo], mailer, "http://x", 720, clock=clock, collector_opts=opts).run_once()
    assert op.calls == 0 and demo.calls == 1


def test_serve_default_refresh_interval_for_real_sources(monkeypatch, db_path):
    captured = {}

    class FakeRefresher:
        def __init__(self, db, sources, mailer, base, minutes):
            captured["minutes"] = minutes

        def start(self):
            pass

    class FakeApp:
        extensions = {"flightagg": {"sources": [SerpApiSource("k")], "mailer": None}}

        def run(self, **kw):
            pass
    monkeypatch.setattr(cli, "Refresher", FakeRefresher)
    monkeypatch.setattr(cli, "create_app", lambda db: FakeApp())
    cli.serve(["--db", db_path])
    assert captured["minutes"] >= 360
    FakeApp.extensions = {"flightagg": {"sources": [FakeSource("demo")], "mailer": None}}
    cli.serve(["--db", db_path])
    assert captured["minutes"] == 15


def test_cli_search_prints_table_and_status(monkeypatch, tmp_path, capsys):
    op = Opener()
    monkeypatch.setattr("urllib.request.urlopen", op)
    monkeypatch.setenv("SERPAPI_KEY", KEY)
    for k in ("FLIGHTAGG_SOURCES", "AMADEUS_KEY"):
        monkeypatch.delenv(k, raising=False)
    rc = cli.main(["search", "jfk", "lhr", "2026-12-20", "--cabin", "economy", "--db", str(tmp_path / "c.db")])
    out = capsys.readouterr().out
    assert rc == 0 and op.calls == 1
    lines = out.splitlines()
    assert lines[0].split() == ["airline", "flight", "depart", "arrive", "stops", "price", "source"]
    assert "Aer Lingus" in lines[1] and "$489.00" in lines[1] and "EI104/EI154" in lines[1]  # cheapest first
    assert "British Airways" in out and "$612.00" in out and "2026-12-20 19:00" in out
    assert "serpapi: ok (3 flights, 0 dropped)" in out and KEY not in out


def test_cli_search_reports_source_error(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("urllib.request.urlopen", Opener(http_error(401)))
    monkeypatch.setenv("SERPAPI_KEY", KEY)
    rc = cli.main(["search", "JFK", "LHR", "2026-12-20", "--db", str(tmp_path / "c.db")])
    out = capsys.readouterr().out
    assert rc == 1 and "serpapi: ERROR serpapi rejected the API key (HTTP 401)" in out and "(no flights)" in out
    assert KEY not in out


def test_cli_search_demo_offline(monkeypatch, tmp_path, capsys):
    for k in ("SERPAPI_KEY", "AMADEUS_KEY", "AMADEUS_SECRET", "FLIGHTAGG_SOURCES"):
        monkeypatch.delenv(k, raising=False)
    assert cli.main(["search", "JFK", "LAX", "2026-12-20", "--db", str(tmp_path / "c.db")]) == 0
    assert "demo: ok" in capsys.readouterr().out
