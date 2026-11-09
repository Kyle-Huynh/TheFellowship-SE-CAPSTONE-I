import json
import urllib.parse
from pathlib import Path

import pytest

from fa_helpers import NOW, FakeSource, raw, signup
from flightagg.db import ApiStore
from flightagg.sources.base import SourceError
from flightagg.sources.serpapi import SerpApiSource, parse_booking_options
from test_fa_serpapi import FIXTURE, KEY, Opener, http_error

BOOKING = json.loads((Path(__file__).parent / "fixtures" / "serpapi_booking_options.json").read_text())
QS = "origin=JFK&dest=LHR&date=2026-12-20"


def serp(*responses, **kw):
    op = Opener(*responses)
    kw.setdefault("clock", lambda: NOW)
    return op, SerpApiSource(KEY, opener=op, store=ApiStore(), **kw)


@pytest.fixture
def world(make_app):
    """Logged-in client over a SerpApiSource whose fake network returns the search fixture, then BOOKING."""
    op, src = serp(FIXTURE, BOOKING)
    app = make_app([src])
    c = app.test_client()
    signup(c)
    flights = c.get(f"/api/search?{QS}").get_json()["flights"]
    assert op.calls == 1
    return c, op, src, {f["flight_num"]: f for f in flights}


# ---- parsing ------------------------------------------------------------------

def test_parse_booking_options():
    opts = parse_booking_options(BOOKING)
    assert [o["provider"] for o in opts] == ["British Airways", "Expedia", "Sketchy", "OpenTravel"]  # nameless/junk skipped
    ba, expedia, sketchy, open_travel = opts
    assert (ba["method"], ba["price"], ba["url"]) == ("POST", 612.0, "https://www.google.com/travel/clk/f?t=abc")
    assert ba["post_data"].startswith("u=AAAA")
    assert (expedia["method"], expedia["post_data"]) == ("GET", None)
    assert sketchy["url"] is None                                   # javascript: dropped
    assert open_travel["url"] is None and open_travel["price"] == 605.5  # plain http is not an allowed target
    assert parse_booking_options({}) == [] and parse_booking_options({"booking_options": None}) == []


# ---- source: cache, quota, failures -------------------------------------------

def test_booking_options_cached_and_metered_once():
    op, src = serp(BOOKING)
    kw = dict(origin="JFK", dest="LHR", day="2026-12-20", cabin="economy", passengers=2, token="tok-1")
    a = src.booking_options(**kw)
    b = src.booking_options(**kw)
    assert a == b and op.calls == 1 and src.store.usage("serpapi", "2026-11") == 1
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(op.requests[0]).query))
    assert q["booking_token"] == "tok-1" and q["adults"] == "2" and q["outbound_date"] == "2026-12-20"
    src.booking_options(**{**kw, "token": "tok-2"})                  # another itinerary: another call
    assert op.calls == 2


def test_booking_respects_quota_guard():
    op, src = serp(BOOKING, monthly_limit=1)
    src.store.usage_incr("serpapi", "2026-11")
    with pytest.raises(SourceError, match="quota guard"):
        src.booking_options(origin="JFK", dest="LHR", day="2026-12-20", cabin="economy", passengers=1, token="t")
    assert op.calls == 0


def test_booking_failure_is_not_retried_immediately_and_timeouts_are_billed():
    op, src = serp(TimeoutError("read timed out"), BOOKING)
    kw = dict(origin="JFK", dest="LHR", day="2026-12-20", cabin="economy", passengers=1, token="t")
    with pytest.raises(SourceError, match="request failed"):
        src.booking_options(**kw)
    assert src.store.usage("serpapi", "2026-11") == 1               # the request may have run on SerpAPI's side
    with pytest.raises(SourceError):
        src.booking_options(**kw)                                    # negative-cached: no second metered call
    assert op.calls == 1


def test_booking_http_error_scrubs_key():
    op, src = serp(http_error(500, {"error": f"boom {KEY}"}))
    with pytest.raises(SourceError) as e:
        src.booking_options(origin="JFK", dest="LHR", day="2026-12-20", cabin="economy", passengers=1, token="t")
    assert KEY not in str(e.value)


# ---- endpoints ----------------------------------------------------------------

def test_search_flights_link_to_airline_sites_and_flag_booking(world):
    _, _, _, flights = world
    ba, ei, lh = flights["BA178"], flights["EI104/EI154"], flights["LH401/LH902"]
    assert ba["url"] == "https://www.britishairways.com" and ei["url"] == "https://www.aerlingus.com"
    assert lh["url"] == "https://www.lufthansa.com"
    assert all("google" not in f["url"] for f in flights.values())
    assert ba["booking_available"] is True and ba["airline_iata"] == "BA"
    assert ba["airline_logo"] == "https://www.gstatic.com/flights/airline_logos/70px/BA.png"
    assert KEY not in json.dumps(flights) and "booking_token" not in json.dumps(flights)


def test_booking_lists_exact_options(world):
    c, op, _, flights = world
    fid = flights["BA178"]["flight_id"]
    r = c.get(f"/api/flights/{fid}/booking")
    body = r.get_json()
    assert r.status_code == 200 and body["available"] is True and body["source"] == "serpapi" and body["reason"] is None
    assert op.calls == 2 and "booking_token=" in op.requests[1]
    opts = body["options"]
    assert [o["provider"] for o in opts] == ["British Airways", "Expedia"]   # invalid urls never returned
    assert opts[0]["method"] == "POST" and opts[0]["url"] == f"/api/flights/{fid}/booking/go?option=0&passengers=1"
    assert opts[0]["post_data"].startswith("u=AAAA")
    assert opts[1] == {"provider": "Expedia", "price": 598.0, "method": "GET", "post_data": None,
                       "url": "https://www.google.com/travel/clk/f?t=def"}
    assert all(o["url"].startswith(("https://", "/api/")) for o in opts)
    assert KEY not in json.dumps(body)
    c.get(f"/api/flights/{fid}/booking")                                     # served from cache
    assert op.calls == 2


def test_booking_requires_login_and_valid_flight(world, make_app):
    c, _, _, flights = world
    fid = flights["BA178"]["flight_id"]
    assert make_app([]).test_client().get(f"/api/flights/{fid}/booking").status_code == 401
    assert c.get("/api/flights/9999/booking").status_code == 404
    assert c.get(f"/api/flights/{fid}/booking?passengers=x").status_code == 400
    assert c.get(f"/api/flights/{fid}/booking/go?option=x").status_code == 400


def test_booking_go_post_form_is_escaped_and_targets_https(world):
    c, _, _, flights = world
    fid = flights["BA178"]["flight_id"]
    r = c.get(f"/api/flights/{fid}/booking/go?option=0")
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and r.mimetype == "text/html"
    assert 'method="post" action="https://www.google.com/travel/clk/f?t=abc"' in page
    assert 'name="u" value="AAAA+bbb="' in page
    assert "<script>alert" not in page and "&gt;&lt;script&gt;alert(1)&lt;/script&gt;" in page.replace("&quot;", "")
    assert 'name="empty" value=""' in page
    assert 'onload="document.forms[0].submit()"' in page and "<noscript>" in page
    assert r.headers["Cache-Control"] == "no-store" and r.headers["Referrer-Policy"] == "no-referrer"
    assert KEY not in page


def test_booking_go_get_option_redirects_and_bad_option_404(world):
    c, _, _, flights = world
    fid = flights["BA178"]["flight_id"]
    r = c.get(f"/api/flights/{fid}/booking/go?option=1")
    assert r.status_code == 302 and r.headers["Location"] == "https://www.google.com/travel/clk/f?t=def"
    for n in (2, 3, -1, 99):  # the invalid-url options were filtered out, so indexes past 1 do not exist
        assert c.get(f"/api/flights/{fid}/booking/go?option={n}").status_code == 404


def test_booking_falls_back_to_airline_when_quota_hit(make_app):
    op, src = serp(FIXTURE, BOOKING, monthly_limit=1)    # the search used the only allowed call
    c = make_app([src]).test_client()
    signup(c)
    fid = c.get(f"/api/search?{QS}").get_json()["flights"][0]["flight_id"]
    body = c.get(f"/api/flights/{fid}/booking").get_json()
    assert op.calls == 1                                                      # guard held: no extra metered call
    assert body["available"] is False and body["source"] == "airline" and "quota" in body["reason"]
    assert len(body["options"]) == 1
    o = body["options"][0]
    assert o["url"].startswith("https://www.") and "google" not in o["url"] and o["method"] == "GET" and o["price"] is None
    r = c.get(f"/api/flights/{fid}/booking/go?option=0")                    # go page degrades to the airline too
    assert r.status_code == 302 and r.headers["Location"] == o["url"]


def test_booking_falls_back_on_source_failure(make_app):
    op, src = serp(FIXTURE, TimeoutError("slow"))
    c = make_app([src]).test_client()
    signup(c)
    fid = c.get(f"/api/search?{QS}").get_json()["flights"][0]["flight_id"]
    body = c.get(f"/api/flights/{fid}/booking").get_json()
    assert body["available"] is False and body["options"][0]["url"].startswith("https://www.")
    assert KEY not in json.dumps(body)


def test_booking_without_token_or_serpapi_source(make_app):
    c = make_app([FakeSource("s", [raw(flight_num="UA 100", airline="United Airlines", url="")])]).test_client()
    signup(c)
    f = c.get("/api/search?origin=JFK&dest=LAX&date=2026-11-13").get_json()["flights"][0]
    assert f["booking_available"] is False
    body = c.get(f"/api/flights/{f['flight_id']}/booking").get_json()
    assert body["available"] is False and body["source"] == "airline"
    assert body["options"][0]["provider"] == "United Airlines"
    assert body["options"][0]["url"].startswith("https://www.united.com/")


def test_hidden_flight_has_no_booking(world):
    c, _, _, flights = world
    fid = flights["BA178"]["flight_id"]
    import sqlite3
    # hide directly: hidden flights must not leak a booking path
    conn = sqlite3.connect(c.application.extensions["flightagg"]["db_path"])
    conn.execute("UPDATE flights SET hidden=1 WHERE flight_id=?", (fid,))
    conn.commit()
    conn.close()
    assert c.get(f"/api/flights/{fid}/booking").status_code == 404
