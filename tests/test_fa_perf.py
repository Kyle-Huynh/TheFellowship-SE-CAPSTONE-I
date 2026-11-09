import threading
import time
from datetime import date

import pytest

from fa_helpers import FLIGHT_DAY, NOW, Clock, FakeMailer, FakeSource, raw, signup, ts
from flightagg import collector
from flightagg.collector import ResultCache, search_many
from flightagg.models import SearchQuery
from flightagg.sources.base import SourceError

BACK_DAY = "2026-11-20"
ROUND = f"/api/search?origin=JFK&dest=LAX&date={FLIGHT_DAY}&return_date={BACK_DAY}&trip_type=round"
ONE = f"/api/search?origin=JFK&dest=LAX&date={FLIGHT_DAY}"


def legs(q):
    """Two flights per leg; the return leg is a different route so the legs are distinguishable."""
    return [raw(flight_num="AA1" if q.origin == "JFK" else "AA2", origin=q.origin, dest=q.dest, price=300.0,
                d_ts=ts(5 if q.origin == "JFK" else 12, 9), a_ts=ts(5 if q.origin == "JFK" else 12, 15)),
            raw(flight_num="BB1" if q.origin == "JFK" else "BB2", origin=q.origin, dest=q.dest, price=200.0,
                d_ts=ts(5 if q.origin == "JFK" else 12, 10), a_ts=ts(5 if q.origin == "JFK" else 12, 16))]


def logged_in(make_app, sources, email="user@example.com", **kw):
    app = make_app(sources, **kw)
    c = app.test_client()
    signup(c, email)
    return app, c


# ---- round trips ---------------------------------------------------------------

def test_round_trip_legs_run_in_parallel(make_app):
    src = FakeSource("slow", legs, delay=0.5)
    _, c = logged_in(make_app, [src])
    t = time.perf_counter()
    body = c.get(ROUND).get_json()
    elapsed = time.perf_counter() - t
    assert src.calls == 2 and len(body["flights"]) == 2 and len(body["return_flights"]) == 2
    assert elapsed < 0.9, elapsed  # serial legs would need >= 1.0 s
    assert body["sourceStatus"][0]["count"] == 4  # per-leg status is merged as before


def test_round_trip_leg_failure_is_reported_not_fatal(make_app):
    def one_leg(q):
        if q.origin == "LAX":
            raise SourceError("return leg broke", permanent=True)
        return legs(q)
    _, c = logged_in(make_app, [FakeSource("s", one_leg)])
    body = c.get(ROUND).get_json()
    assert len(body["flights"]) == 2 and body["return_flights"] == []
    assert body["sourceStatus"][0]["ok"] is False and "return leg broke" in body["sourceStatus"][0]["error"]


# ---- search timing -------------------------------------------------------------

def test_timing_in_body_and_server_timing_header(make_app):
    _, c = logged_in(make_app, [FakeSource("s", legs)])
    r = c.get(ONE)
    t = r.get_json()["timing_ms"]
    assert set(t) == {"parse", "fetch", "clean", "save", "alerts", "shape", "cached"} and t["cached"] is False
    assert all(isinstance(v, (int, float)) and v >= 0 for k, v in t.items() if k != "cached")
    header = r.headers["Server-Timing"]
    for name in ("parse", "fetch", "clean", "save", "alerts", "shape", "json", "total"):
        assert f"{name};dur=" in header


# ---- result cache --------------------------------------------------------------

def test_repeat_search_and_refilter_skip_the_sources(make_app):
    src = FakeSource("s", legs)
    _, c = logged_in(make_app, [src], result_cache=ResultCache(60))
    first = c.get(ONE).get_json()
    assert src.calls == 1 and first["timing_ms"]["cached"] is False
    again = c.get(ONE + "&sort=duration&order=desc&currency=EUR&stops=0").get_json()
    assert src.calls == 1 and again["timing_ms"]["cached"] is True
    assert again["currency"] == "EUR" and again["count"] == 2
    assert again["sourceStatus"] == first["sourceStatus"]
    assert c.get(ONE + "&airlines=nobody").get_json()["count"] == 0 and src.calls == 1   # filters apply to cached data
    c.get("/api/search?origin=JFK&dest=LAX&date=2026-11-14")                          # different query: real call
    c.get(ONE + "&passengers=2")                                                          # passengers are part of the key
    assert src.calls == 3


def test_cache_entries_expire(make_app):
    t = [0.0]
    src = FakeSource("s", legs)
    _, c = logged_in(make_app, [src], result_cache=ResultCache(60, clock=lambda: t[0]))
    c.get(ONE)
    t[0] = 59
    c.get(ONE)
    assert src.calls == 1
    t[0] = 61
    c.get(ONE)
    assert src.calls == 2


def test_failed_searches_are_not_cached_and_partial_ones_expire_fast(make_app):
    t = [0.0]
    bad = FakeSource("bad", error=SourceError("down", permanent=True))
    ok = FakeSource("ok", legs)
    cache = ResultCache(60, partial_ttl=15, clock=lambda: t[0])
    _, c = logged_in(make_app, [bad], result_cache=cache)
    c.get(ONE)
    c.get(ONE)
    assert bad.calls == 2                       # nothing usable came back: never cached
    _, c2 = logged_in(make_app, [bad, ok], "two@example.com", result_cache=ResultCache(60, partial_ttl=15, clock=lambda: t[0]))
    c2.get(ONE)
    t[0] = 10
    c2.get(ONE)
    assert ok.calls == 1
    t[0] = 16
    c2.get(ONE)
    assert ok.calls == 2                        # partial result expired after partial_ttl, not ttl


def test_admin_hide_invalidates_cache(make_app):
    from conftest import ADMIN
    src = FakeSource("s", legs)
    app, c = logged_in(make_app, [src], result_cache=ResultCache(60))
    flights = c.get(ONE).get_json()["flights"]
    admin = app.test_client()
    assert admin.post("/api/login", json={"email": ADMIN["ADMIN_EMAIL"], "password": ADMIN["ADMIN_PASSWORD"]}).status_code == 200
    assert admin.delete(f"/api/admin/flights/{flights[0]['flight_id']}").status_code == 200
    body = c.get(ONE).get_json()
    assert body["count"] == 1 and body["timing_ms"]["cached"] is False


def test_cache_is_off_by_default_in_tests_and_on_in_production(make_app, db_path):
    from flightagg.app import create_app
    src = FakeSource("s", legs)
    _, c = logged_in(make_app, [src])
    c.get(ONE)
    c.get(ONE)
    assert src.calls == 2
    prod = create_app(db_path, sources=[src], mailer=FakeMailer(), env={}, clock=Clock(NOW))
    assert prod.extensions["flightagg"]["result_cache"].ttl == 90
    off = create_app(db_path, sources=[src], mailer=FakeMailer(), env={"FLIGHTAGG_RESULT_CACHE_SECONDS": "0"})
    assert off.extensions["flightagg"]["result_cache"].ttl == 0


def test_result_cache_returns_independent_status_copies():
    cache = ResultCache(60)
    cache.put("k", [{"x": 1}], [{"name": "s", "ok": True}])
    flights, status = cache.get("k")
    status[0]["ok"] = False
    assert cache.get("k")[1][0]["ok"] is True


# ---- alerts off the request path -----------------------------------------------

def test_alerts_do_not_block_the_search(make_app, mailer):
    gate = threading.Event()
    sent = []

    class SlowMailer:
        def send(self, to, subject, body):
            gate.wait(5)
            sent.append(to)

    src = FakeSource("s", lambda q: [raw(price=100.0)])
    app = make_app([src], mailer=SlowMailer(), async_alerts=True)
    c = app.test_client()
    signup(c, "watcher@example.com")
    assert c.post("/api/saved-searches", json={"origin": "JFK", "dest": "LAX", "max_price": 500}).status_code == 201
    t = time.perf_counter()
    body = c.get(ONE).get_json()
    assert time.perf_counter() - t < 1.0 and body["count"] == 1       # the mail is still stuck behind the gate
    assert sent == []
    gate.set()
    app.extensions["flightagg"]["alert_pool"].submit(lambda: None).result(timeout=5)  # drain the single worker
    assert sent == ["watcher@example.com"]


def test_alerts_still_sent_synchronously_when_disabled(make_app, mailer):
    app, c = logged_in(make_app, [FakeSource("s", lambda q: [raw(price=100.0)])])
    c.post("/api/saved-searches", json={"origin": "JFK", "dest": "LAX", "max_price": 500})
    c.get(ONE)
    assert len(mailer.sent) == 1


def test_cached_search_does_not_recheck_alerts(make_app, mailer):
    app, c = logged_in(make_app, [FakeSource("s", lambda q: [raw(price=100.0)])], result_cache=ResultCache(60))
    c.post("/api/saved-searches", json={"origin": "JFK", "dest": "LAX", "max_price": 500})
    r = c.get(ONE).get_json()["timing_ms"]
    assert len(mailer.sent) == 1 and r["cached"] is False
    assert c.get(ONE).get_json()["timing_ms"]["alerts"] == 0.0


def test_alert_failure_in_background_is_contained(make_app):
    class Boom:
        def send(self, *a):
            raise RuntimeError("smtp down")

    app = make_app([FakeSource("s", lambda q: [raw(price=100.0)])], mailer=Boom(), async_alerts=True)
    c = app.test_client()
    signup(c)
    c.post("/api/saved-searches", json={"origin": "JFK", "dest": "LAX", "max_price": 500})
    assert c.get(ONE).status_code == 200
    app.extensions["flightagg"]["alert_pool"].submit(lambda: None).result(timeout=5)


# ---- collector fan-out ----------------------------------------------------------

Q1 = SearchQuery("JFK", "LAX", date(2026, 11, 13), date(2026, 11, 13))
Q2 = SearchQuery("LAX", "JFK", date(2026, 11, 20), date(2026, 11, 20))


def test_budget_does_not_wait_for_finished_sources(conn):
    t = time.perf_counter()
    (flights, status), = search_many(conn, [FakeSource("a", legs), FakeSource("b", legs)], [Q1], budget=30)
    assert time.perf_counter() - t < 2 and all(s["ok"] for s in status)


def test_slow_source_times_out_without_blocking_fast_ones(conn):
    slow, fast = FakeSource("slow", legs, delay=1.5), FakeSource("fast", legs)
    t = time.perf_counter()
    (flights, status), = search_many(conn, [slow, fast], [Q1], budget=0.3)
    assert time.perf_counter() - t < 1.5
    by = {s["name"]: s for s in status}
    assert by["slow"]["error"] == "timed out" and by["fast"]["ok"] and len(flights) == 2


def test_retries_stop_once_the_search_has_answered():
    src = FakeSource("flaky", error=SourceError("boom"))
    cancel = threading.Event()
    cancel.set()
    t = time.perf_counter()
    with pytest.raises(SourceError):
        collector._fetch(src, Q1, 3, 5, cancel)
    assert src.calls == 1 and time.perf_counter() - t < 1        # no 5 s backoff, no metered retry


def test_failing_source_retries_with_backoff_but_others_are_unaffected(conn):
    flaky = FakeSource("flaky", legs, error=SourceError("blip"), fail_first=2)
    (flights, status), = search_many(conn, [flaky, FakeSource("ok", legs)], [Q1], backoff=0.01)
    assert flaky.calls == 3 and all(s["ok"] for s in status)


def test_search_many_one_fanout_for_all_legs(conn):
    src = FakeSource("s", legs, delay=0.4)
    t = time.perf_counter()
    res = search_many(conn, [src], [Q1, Q2])
    assert time.perf_counter() - t < 0.75 and src.calls == 2
    assert [f["flight_num"] for f in res[0][0]] == ["AA1", "BB1"] and [f["flight_num"] for f in res[1][0]] == ["AA2", "BB2"]


def test_single_transaction_saves_every_leg(conn):
    timing = {}
    search_many(conn, [FakeSource("s", legs)], [Q1, Q2], timing=timing)
    assert conn.execute("SELECT COUNT(*) FROM flights").fetchone()[0] == 4
    assert conn.execute("SELECT COUNT(*) FROM price_records").fetchone()[0] == 4
    assert {"fetch_ms", "clean_ms", "save_ms", "cache_hits"} <= set(timing)
