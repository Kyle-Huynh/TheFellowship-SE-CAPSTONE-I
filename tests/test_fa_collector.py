import math
import time
from datetime import date

import pytest

from fa_helpers import NOW, FakeSource, raw, ts
from flightagg.collector import search_all
from flightagg.models import SearchQuery, validate_raw
from flightagg.sources.base import SourceError

Q = SearchQuery("JFK", "LAX", date(2026, 11, 13), date(2026, 11, 13))


def run(conn, sources, **kw):
    kw.setdefault("backoff", 0)
    return search_all(conn, sources, Q, now=lambda: NOW, **kw)


def status(st, name):
    return next(s for s in st if s["name"] == name)


def test_failing_source_gets_three_attempts_then_reports_error(conn):
    bad = FakeSource("bad", error=SourceError("boom"))
    flights, st = run(conn, [bad])
    assert bad.calls == 3
    assert flights == []
    assert status(st, "bad")["ok"] is False and "boom" in status(st, "bad")["error"]


def test_source_recovers_on_retry(conn):
    flaky = FakeSource("flaky", [raw()], error=SourceError("blip"), fail_first=2)
    flights, st = run(conn, [flaky])
    assert flaky.calls == 3 and len(flights) == 1
    assert status(st, "flaky") == {"name": "flaky", "ok": True, "error": None, "count": 1, "dropped": 0}


def test_one_failed_source_does_not_block_others(conn):
    bad = FakeSource("bad", error=RuntimeError("kaput"))
    good = FakeSource("good", [raw(), raw(flight_num="XX200", price=150.0)])
    flights, st = run(conn, [bad, good])
    assert len(flights) == 2
    assert [(s["name"], s["ok"]) for s in st] == [("bad", False), ("good", True)]
    assert status(st, "good")["count"] == 2


def test_slow_source_times_out_without_blocking(conn):
    slow = FakeSource("slow", [raw(flight_num="SL1")], delay=1.0)
    fast = FakeSource("fast", [raw()])
    t0 = time.time()
    flights, st = run(conn, [slow, fast], budget=0.2)
    assert time.time() - t0 < 0.9
    assert [f["flight_num"] for f in flights] == ["XX100"]
    assert status(st, "slow")["ok"] is False and "timed out" in status(st, "slow")["error"]


BAD = [
    dict(price=0), dict(price=-5.0), dict(price=math.nan), dict(price=None), dict(price="12"),
    dict(airline=""), dict(airline=None), dict(airline="   "),
    dict(d_ts=0), dict(d_ts=None), dict(a_ts=None), dict(a_ts=0),
    dict(a_ts=ts(5, 8)),  # arrives before departing
    dict(currency="XXX"), dict(origin="SFO"), dict(cabin="business"), dict(stops=-1),
]


@pytest.mark.parametrize("override", BAD, ids=lambda o: str(o))
def test_bad_data_is_dropped(conn, override):
    src = FakeSource("s", [raw(flight_num="GOOD1"), raw(flight_num="BAD1", **override)])
    flights, st = run(conn, [src])
    assert [f["flight_num"] for f in flights] == ["GOOD1"]
    assert status(st, "s")["count"] == 1 and status(st, "s")["dropped"] == 1
    assert conn.execute("SELECT COUNT(*) FROM flights WHERE flight_num='BAD1'").fetchone()[0] == 0


def test_non_flight_objects_are_dropped(conn):
    flights, st = run(conn, [FakeSource("s", [{"price": 5}, None, raw()])])
    assert len(flights) == 1 and status(st, "s")["dropped"] == 2


def test_validate_raw_reasons():
    assert validate_raw(raw()) is None
    assert validate_raw(raw(price=0)) == "invalid price"
    assert validate_raw(raw(airline="")) == "missing airline"
    assert validate_raw(raw(d_ts=None)) == "missing times"


def test_dedupe_keeps_cheapest_listing(conn):
    a = FakeSource("a", [raw(price=250.0)])
    b = FakeSource("b", [raw(price=220.0), raw(flight_num="XX300", price=99.0)])
    flights, st = run(conn, [a, b])
    assert len(flights) == 2
    dup = next(f for f in flights if f["flight_num"] == "XX100")
    assert dup["price_cents"] == 22000 and dup["website"] == "b"
    assert conn.execute("SELECT COUNT(*) FROM flights").fetchone()[0] == 2
    assert status(st, "a")["count"] == 1 and status(st, "b")["count"] == 2


def test_dedupe_within_one_source(conn):
    flights, _ = run(conn, [FakeSource("a", [raw(price=250.0), raw(price=240.0)])])
    assert len(flights) == 1 and flights[0]["price_cents"] == 24000


def test_prices_converted_to_usd(conn):
    flights, _ = run(conn, [FakeSource("a", [raw(price=92.0, currency="EUR")])])
    assert flights[0]["price_cents"] == 10000


def test_price_records_appended_only_on_change(conn):
    t = [NOW]
    price = [200.0]
    src = FakeSource("a", lambda q: [raw(price=price[0])])

    def go():
        return search_all(conn, [src], Q, backoff=0, now=lambda: t[0])

    go()
    go()  # same price, same hour: no new record
    assert conn.execute("SELECT COUNT(*) FROM price_records").fetchone()[0] == 1
    t[0] += 60
    price[0] = 180.0
    go()
    rows = conn.execute("SELECT price_cents FROM price_records ORDER BY rec_id").fetchall()
    assert [r[0] for r in rows] == [20000, 18000]
    assert conn.execute("SELECT COUNT(*) FROM flights").fetchone()[0] == 1


def test_history_backfill_only_for_new_flights(conn):
    hist = tuple((NOW - k * 86400, 200.0 + k) for k in range(3, 0, -1))
    src = FakeSource("a", [raw(history=hist)])
    run(conn, [src])
    run(conn, [src])
    assert conn.execute("SELECT COUNT(*) FROM price_records").fetchone()[0] == 4


def test_hidden_flights_are_excluded_but_kept(conn):
    src = FakeSource("a", [raw(), raw(flight_num="XX200")])
    run(conn, [src])
    conn.execute("UPDATE flights SET hidden=1 WHERE flight_num='XX100'")
    conn.commit()
    flights, _ = run(conn, [src])
    assert [f["flight_num"] for f in flights] == ["XX200"]


def test_upsert_keeps_admin_edits_and_fills_policy(conn):
    run(conn, [FakeSource("a", [raw(carry_on=None)])])
    conn.execute("UPDATE flights SET airline='Edited Air'")
    conn.commit()
    flights, _ = run(conn, [FakeSource("a", [raw(carry_on="2 bags")])])
    assert flights[0]["airline"] == "Edited Air" and flights[0]["carry_on"] == "2 bags"


def test_no_sources_is_fine(conn):
    assert run(conn, []) == ([], [])
