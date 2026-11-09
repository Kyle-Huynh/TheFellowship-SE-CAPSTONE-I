import json
import re
import sqlite3

import pytest

from fa_helpers import FLIGHT_DAY, FakeSource, raw, signup
from flightagg import airlines
from flightagg.db import connect, init_db
from flightagg.query import flight_json, site_url
from flightagg.sources.demo import DemoSource


def test_data_file_covers_major_airlines():
    data = airlines._DATA
    assert len(data) >= 120
    for code in "AA UA DL WN B6 AS NK F9 G4 HA BA VS EI LH LX OS AF KL IB VY FR U2 W6 AZ TP SK DY AY TK EK QR EY SQ CX QF NH JL KE OZ AC WS AM AV LA CM ET SA MS".split():
        assert code in data, code
    for code, a in data.items():
        assert re.fullmatch(r"[A-Z0-9]{2}", code) and not code.isdigit()
        assert a["name"] and a["url"].startswith("https://www.") and airlines.safe_http_url(a["url"])
        if a.get("deeplink"):
            assert a["deeplink"].startswith("https://")
            assert set(re.findall(r"\{(\w+)\}", a["deeplink"])) <= {"origin", "dest", "date", "passengers"}


@pytest.mark.parametrize("num,expected", [
    ("AA 100", "AA"), ("AA100", "AA"), ("B6 123", "B6"), ("B6123", "B6"), ("U2 1234", "U2"), ("U21234", "U2"),
    ("9W 4", "9W"), ("6E 204", "6E"), ("EI104/EI154", "EI"), ("ei 104", "EI"), (" LH401A ", "LH"),
    ("1234", None), ("12 345", None), ("", None), (None, None), ("Flight", None), ("AAA100", None)])
def test_code_from_flight_number(num, expected):
    assert airlines.code_from_flight_number(num) == expected


@pytest.mark.parametrize("name,code", [
    ("American", "AA"), ("American Airlines", "AA"), ("Delta", "DL"), ("Delta Air Lines", "DL"), ("JetBlue", "B6"),
    ("JetBlue Airways", "B6"), ("jetblue", "B6"), ("United Airlines", "UA"), ("Southwest", "WN"), ("Air France", "AF"),
    ("KLM Royal Dutch Airlines", "KL"), ("Air India", "AI"), ("Air India Express", "IX"), ("Lufthansa", "LH"),
    ("Aeroméxico", "AM"), ("Widerøe", "WF"), ("TAP Air Portugal", "TP"), ("Turkish", "TK"), ("", None), (None, None),
    ("Totally Unknown Air", None)])
def test_code_from_name(name, code):
    assert airlines.code_from_name(name) == code


def test_resolve_iata_priority():
    assert airlines.resolve_iata("AA 100", "Delta") == "AA"          # a known prefix wins
    assert airlines.resolve_iata("", "Delta") == "DL"                 # no number: name
    assert airlines.resolve_iata("ZZ100", "American") == "AA"         # unlisted prefix loses to a name match
    assert airlines.resolve_iata("ZZ100", "Zed Air") == "ZZ"          # ...but is kept when nothing else matches
    assert airlines.resolve_iata("1234", "Zed Air") is None


def test_logo_url():
    assert airlines.logo_url("ba") == "https://www.gstatic.com/flights/airline_logos/70px/BA.png"
    assert airlines.logo_url("6E").endswith("/6E.png")
    assert airlines.logo_url(None) is None and airlines.logo_url("BAA") is None and airlines.logo_url("") is None


def test_booking_url_homepage_and_deeplink():
    assert airlines.booking_url("AA", "JFK", "LAX", "2026-12-20") == "https://www.aa.com"
    assert airlines.booking_url("zz", "JFK", "LAX", "2026-12-20") is None
    ua = airlines.booking_url("UA", "JFK", "LAX", "2026-12-20", 2)
    assert ua.startswith("https://www.united.com/") and "f=JFK" in ua and "t=LAX" in ua and "d=2026-12-20" in ua and "px=2" in ua
    fr = airlines.booking_url("FR", "DUB", "STN", "2026-12-20")
    assert "originIata=DUB" in fr and "destinationIata=STN" in fr and "dateOut=2026-12-20" in fr
    assert "{" not in ua and "{" not in fr


def test_safe_http_url():
    assert airlines.safe_http_url("https://a.example/x") and airlines.safe_http_url("http://a.example")
    for bad in ("javascript:alert(1)", "ftp://x.example", "//x.example", "/relative", "", None, "https://", "data:text/html,hi"):
        assert airlines.safe_http_url(bad) is None


# ---- API output -------------------------------------------------------------

def f_dict(**kw):
    base = dict(flight_id=1, flight_num="BA178", airline="British Airways", origin="JFK", dest="LHR", d_ts=1797793200,
                a_ts=1797836400, stops=0, cabin="economy", price_cents=61200, url="", carry_on=None, cancellation=None,
                pets=None, airline_logo=None, booking_token=None, website="serpapi")
    base.update(kw)
    return base


def test_flight_json_logo_derivation_and_iata():
    j = flight_json(f_dict())
    assert j["airline_iata"] == "BA" and j["airline_logo"] == "https://www.gstatic.com/flights/airline_logos/70px/BA.png"
    assert j["booking_available"] is False and "booking_token" not in j
    stored = "https://www.gstatic.com/flights/airline_logos/70px/custom.png"
    assert flight_json(f_dict(airline_logo=stored))["airline_logo"] == stored           # source logo wins
    assert flight_json(f_dict(airline_logo="http://insecure/x.png"))["airline_logo"].endswith("/BA.png")
    unknown = flight_json(f_dict(flight_num="1234", airline="Mystery"))
    assert unknown["airline_iata"] is None and unknown["airline_logo"] is None         # null when IATA unknown
    assert flight_json(f_dict(booking_token="tok"))["booking_available"] is True
    assert "tok" not in json.dumps(flight_json(f_dict(booking_token="tok")))


def test_site_url_fallbacks():
    assert site_url(f_dict(url="https://www.britishairways.com")) == "https://www.britishairways.com"
    google = "https://www.google.com/travel/flights?q=x"
    assert site_url(f_dict(url=google)) == "https://www.britishairways.com"            # google search is never the answer
    assert site_url(f_dict(url="")) == "https://www.britishairways.com"
    assert site_url(f_dict(url="javascript:alert(1)")) == "https://www.britishairways.com"
    assert site_url(f_dict(url=google, flight_num="1234", airline="Mystery")) == google  # unknown airline: keep what we have
    assert site_url(f_dict(url="", flight_num="1234", airline="Mystery")) == ""
    assert site_url(f_dict(url="", flight_num="UA 1", airline="United", origin="JFK", dest="LAX"), 3).startswith("https://www.united.com/en/us/fsr")
    assert flight_json(f_dict(url="javascript:alert(1)"))["url"] == "https://www.britishairways.com"


def test_demo_flights_carry_logo_and_iata(make_app):
    app = make_app([DemoSource()])
    c = app.test_client()
    signup(c)
    body = c.get(f"/api/search?origin=JFK&dest=LAX&date={FLIGHT_DAY}").get_json()
    assert body["flights"]
    for f in body["flights"]:
        code = f["flight_num"][:2]
        assert f["airline_iata"] == code
        assert f["airline_logo"] == f"https://www.gstatic.com/flights/airline_logos/70px/{code}.png"
        assert f["booking_available"] is False


def test_source_logo_is_stored_and_served(make_app, conn):
    logo = "https://img.example/ba.png"
    app = make_app([FakeSource("s", lambda q: [raw(flight_num="BA178", airline="British Airways", airline_logo=logo),
                                                raw(flight_num="XX9", airline_logo="javascript:alert(1)")])])
    c = app.test_client()
    signup(c)
    flights = {f["flight_num"]: f for f in c.get(f"/api/search?origin=JFK&dest=LAX&date={FLIGHT_DAY}").get_json()["flights"]}
    assert flights["BA178"]["airline_logo"] == logo
    assert flights["XX9"]["airline_logo"].endswith("/XX.png")                           # bad source logo ignored, derived
    assert conn.execute("SELECT airline_logo FROM flights WHERE flight_num='BA178'").fetchone()[0] == logo
    assert conn.execute("SELECT airline_logo FROM flights WHERE flight_num='XX9'").fetchone()[0] is None


# ---- migration --------------------------------------------------------------

OLD_FLIGHTS = """
CREATE TABLE flights(
  flight_id INTEGER PRIMARY KEY,
  flight_num TEXT NOT NULL, airline TEXT NOT NULL,
  origin TEXT NOT NULL, dest TEXT NOT NULL,
  d_ts INTEGER NOT NULL, a_ts INTEGER NOT NULL,
  stops INTEGER NOT NULL DEFAULT 0,
  cabin TEXT NOT NULL DEFAULT 'economy',
  carry_on TEXT, cancellation TEXT, pets TEXT,
  url TEXT NOT NULL DEFAULT '',
  hidden INTEGER NOT NULL DEFAULT 0,
  UNIQUE(flight_num, origin, dest, d_ts, cabin));
INSERT INTO flights(flight_num, airline, origin, dest, d_ts, a_ts, url)
  VALUES('BA178', 'British Airways', 'JFK', 'LHR', 1797793200, 1797836400, 'https://www.google.com/travel/flights?q=x');
"""


def cols(path):
    c = sqlite3.connect(path)
    try:
        return [r[1] for r in c.execute("PRAGMA table_info(flights)")]
    finally:
        c.close()


def test_migration_adds_columns_to_existing_db(tmp_path):
    path = str(tmp_path / "old.db")
    c = sqlite3.connect(path)
    c.executescript(OLD_FLIGHTS)
    c.commit()
    c.close()
    assert "airline_logo" not in cols(path)

    init_db(path)
    assert {"airline_logo", "booking_token"} <= set(cols(path))
    c = connect(path)
    row = c.execute("SELECT * FROM flights").fetchone()
    assert row["flight_num"] == "BA178" and row["airline_logo"] is None and row["booking_token"] is None
    c.close()

    init_db(path)  # idempotent
    assert cols(path).count("airline_logo") == 1


def test_old_db_serves_airline_site_not_google(tmp_path):
    path = str(tmp_path / "old2.db")
    c = sqlite3.connect(path)
    c.executescript(OLD_FLIGHTS)
    c.commit()
    c.close()
    from flightagg.app import create_app
    from conftest import ADMIN
    app = create_app(path, sources=[FakeSource("s", [])], testing=True, env=dict(ADMIN))
    cl = app.test_client()
    signup(cl)
    assert cl.get("/api/flights/1/booking").get_json()["options"][0]["url"] == "https://www.britishairways.com"


def test_new_db_has_columns(db_path):
    assert {"airline_logo", "booking_token"} <= set(cols(db_path))


def test_collector_keeps_logo_and_token_on_recollect(make_app, conn):
    state = {"logo": "https://img.example/a.png", "tok": "T1"}
    app = make_app([FakeSource("s", lambda q: [raw(airline_logo=state["logo"], booking_token=state["tok"])])])
    c = app.test_client()
    signup(c)
    q = f"/api/search?origin=JFK&dest=LAX&date={FLIGHT_DAY}"
    c.get(q)
    state.update(logo=None, tok="T2")  # later listing without a logo keeps the old one; token refreshes
    c.get(q)
    row = conn.execute("SELECT airline_logo, booking_token FROM flights").fetchone()
    assert tuple(row) == ("https://img.example/a.png", "T2")
