
import pytest

from conftest import ADMIN
from fa_helpers import FLIGHT_DAY, FakeSource, raw, signup, ts
from flightagg.sources.base import SourceError

# num, airline, stops, price, dep hour, duration hours
SPEC = [
    ("A1", "Alpha Air", 0, 300.0, 6, 6),
    ("B1", "Beta Jet", 1, 200.0, 12, 9),
    ("C1", "Gamma Wings", 2, 150.0, 20, 14),
    ("D1", "Alpha Air", 0, 400.0, 18, 5),
]


def flights_for(q):
    out = []
    for num, airline, stops, price, hour, dur in SPEC:
        out.append(raw(flight_num=num, airline=airline, stops=stops, price=price, origin=q.origin, dest=q.dest,
                       d_ts=ts(5, hour), a_ts=ts(5, hour) + dur * 3600, cabin=q.cabin,
                       **({"carry_on": None, "cancellation": None, "pets": None} if num == "D1" else {})))
    return out


@pytest.fixture
def env(make_app):
    app = make_app([FakeSource("fake", flights_for)])
    client = app.test_client()
    signup(client)
    return client


def search(client, **params):
    params.setdefault("origin", "JFK")
    params.setdefault("dest", "LAX")
    params.setdefault("date", FLIGHT_DAY)
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(f"/api/search?{qs}")


def nums(r):
    assert r.status_code == 200, r.get_json()
    return [f["flight_num"] for f in r.get_json()["flights"]]


def test_search_response_shape(env):
    body = search(env).get_json()
    assert body["count"] == 4 and body["currency"] == "USD"
    assert body["sourceStatus"] == [{"name": "fake", "ok": True, "error": None, "count": 4, "dropped": 0}]
    assert "estimate" in body["fx_disclaimer"]
    f = next(f for f in body["flights"] if f["flight_num"] == "A1")
    assert f["policy_unavailable"] is False and f["carry_on"] == "1 bag"
    assert f["departure"] == f"{FLIGHT_DAY}T06:00" and f["duration_min"] == 360
    assert f["url"] == "https://test-air.example/XX100" and f["price"] == 300.0
    d1 = next(f for f in body["flights"] if f["flight_num"] == "D1")
    assert d1["policy_unavailable"] is True


@pytest.mark.parametrize("params,expected", [
    ({}, ["C1", "B1", "A1", "D1"]),
    ({"order": "desc"}, ["D1", "A1", "B1", "C1"]),
    ({"sort": "stops"}, ["A1", "D1", "B1", "C1"]),
    ({"sort": "duration"}, ["D1", "A1", "B1", "C1"]),
    ({"sort": "airline"}, ["A1", "D1", "B1", "C1"]),
    ({"sort": "best"}, ["A1", "B1", "D1", "C1"]),
    ({"stops": "0"}, ["A1", "D1"]),
    ({"stops": "1"}, ["B1", "A1", "D1"]),
    ({"airlines": "alpha%20air,gamma%20wings"}, ["C1", "A1", "D1"]),
    ({"max_price": "250"}, ["C1", "B1"]),
    ({"dep_after": "12:00"}, ["C1", "B1", "D1"]),
    ({"dep_before": "12:00"}, ["B1", "A1"]),
    ({"dep_after": "07:00", "dep_before": "19:00"}, ["B1", "D1"]),
    ({"stops": "0", "max_price": "350", "airlines": "Alpha%20Air"}, ["A1"]),
])
def test_filters_and_sorts(env, params, expected):
    assert nums(search(env, **params)) == expected


def test_cabin_filter(env):
    assert nums(search(env, cabin="business")) == ["C1", "B1", "A1", "D1"]  # source honours the query's cabin
    body = search(env, cabin="business").get_json()
    assert {f["cabin"] for f in body["flights"]} == {"business"}


def test_cabin_mismatch_from_source_is_dropped(make_app):
    c = make_app([FakeSource("econ", [raw(origin="JFK", dest="LAX")])]).test_client()
    signup(c)
    body = search(c, cabin="first").get_json()
    assert body["flights"] == [] and body["sourceStatus"][0]["dropped"] == 1


def test_currency_and_passengers(env):
    body = search(env, currency="EUR", passengers=2).get_json()
    a1 = next(f for f in body["flights"] if f["flight_num"] == "A1")
    assert a1["price"] == 276.0 and a1["currency"] == "EUR" and a1["total_price"] == 552.0
    assert nums(search(env, currency="EUR", max_price="150")) == ["C1"]  # 150 USD=138 EUR; 200 USD=184 EUR


def test_default_dates_are_next_14_days(make_app):
    seen = []

    def spy(q):
        seen.append(q)
        return []
    c = make_app([FakeSource("spy", spy)]).test_client()
    signup(c)
    assert c.get("/api/search?origin=jfk&dest=lax").status_code == 200
    q = seen[0]
    assert (q.origin, q.dest) == ("JFK", "LAX")
    assert str(q.date_from) == "2026-11-08" and str(q.date_to) == "2026-11-21"


def test_flex_days_widens_window_but_not_into_past(make_app):
    seen = []
    c = make_app([FakeSource("spy", lambda q: seen.append(q) or [])]).test_client()
    signup(c)
    c.get("/api/search?origin=JFK&dest=LAX&date=2026-11-09&flex_days=3")
    assert (str(seen[0].date_from), str(seen[0].date_to)) == ("2026-11-08", "2026-11-12")


def test_past_date_is_400(env):
    r = search(env, date="2026-11-07")
    assert r.status_code == 400 and "past" in r.get_json()["error"]
    assert search(env, date="2026-11-08").status_code == 200  # today is allowed


@pytest.mark.parametrize("params", [
    {"origin": "JF"}, {"dest": "LAX1"}, {"dest": "JFK"}, {"date": "tomorrow"}, {"sort": "color"},
    {"stops": "5"}, {"currency": "XXX"}, {"passengers": "0"}, {"passengers": "x"}, {"dep_after": "25:00"},
    {"max_price": "cheap"}, {"trip_type": "round"}, {"trip_type": "multi"}, {"order": "up"}, {"cabin": "coach"},
    {"trip_type": "round", "return_date": "2026-11-10"},
])
def test_invalid_params_are_400(env, params):
    assert search(env, **params).status_code == 400


def test_round_trip_returns_both_legs(env):
    body = search(env, trip_type="round", return_date="2026-11-20").get_json()
    assert len(body["flights"]) == 4 and len(body["return_flights"]) == 4
    assert {(f["origin"], f["dest"]) for f in body["return_flights"]} == {("LAX", "JFK")}
    assert body["sourceStatus"][0]["count"] == 8


def test_failed_source_reported_but_search_succeeds(make_app):
    srcs = [FakeSource("down", error=SourceError("503")), FakeSource("up", flights_for)]
    c = make_app(srcs).test_client()
    signup(c)
    body = search(c).get_json()
    assert body["count"] == 4
    assert {s["name"]: s["ok"] for s in body["sourceStatus"]} == {"down": False, "up": True}
    assert "503" in body["sourceStatus"][0]["error"] and srcs[0].calls == 3


def test_all_sources_down_returns_empty_not_error(make_app):
    c = make_app([FakeSource("down", error=SourceError("503"))]).test_client()
    signup(c)
    body = search(c).get_json()
    assert body["flights"] == [] and body["sourceStatus"][0]["ok"] is False


def test_history_endpoint(make_app):
    hist = tuple((ts(0, 12) - k * 86400, 200.0 + k) for k in range(3, 0, -1))
    c = make_app([FakeSource("h", [raw(history=hist)])]).test_client()
    signup(c)
    fid = search(c).get_json()["flights"][0]["flight_id"]
    body = c.get(f"/api/flights/{fid}/history").get_json()
    assert [p["price"] for p in body["points"]] == [203.0, 202.0, 201.0, 200.0]
    assert len(body["daily"]) == 4
    assert c.get("/api/flights/9999/history").status_code == 404


# ---- saved searches ------------------------------------------------------
def test_saved_search_crud_and_ownership(make_app):
    app = make_app([FakeSource()])
    a, b = app.test_client(), app.test_client()
    signup(a, "a@example.com")
    signup(b, "b@example.com")
    r = a.post("/api/saved-searches", json={"origin": "jfk", "dest": "lax", "max_price": 199.5, "max_stops": 1})
    assert r.status_code == 201
    s = r.get_json()["search"]
    assert (s["origin"], s["max_price"], s["active"], s["max_stops"]) == ("JFK", 199.5, True, 1)
    assert "unsub_token" not in s
    sid = s["search_id"]
    assert len(a.get("/api/saved-searches").get_json()["searches"]) == 1
    assert b.get("/api/saved-searches").get_json()["searches"] == []
    assert b.delete(f"/api/saved-searches/{sid}").status_code == 404
    assert b.patch(f"/api/saved-searches/{sid}", json={}).status_code == 404
    assert a.patch(f"/api/saved-searches/{sid}", json={}).get_json()["search"]["active"] is False  # toggles
    assert a.patch(f"/api/saved-searches/{sid}", json={"active": True}).get_json()["search"]["active"] is True
    assert a.delete(f"/api/saved-searches/{sid}").status_code == 200
    assert a.get("/api/saved-searches").get_json()["searches"] == []


@pytest.mark.parametrize("payload", [
    {"origin": "JFK", "dest": "LAX"}, {"origin": "JFK", "dest": "LAX", "max_price": 0},
    {"origin": "JFK", "dest": "LAX", "max_price": "abc"}, {"origin": "JF", "dest": "LAX", "max_price": 100},
    {"origin": "JFK", "dest": "LAX", "max_price": 100, "date_from": "soon"},
    {"origin": "JFK", "dest": "LAX", "max_price": 100, "cabin": "coach"},
    {"origin": "JFK", "dest": "LAX", "max_price": 100, "passengers": "many"},
])
def test_saved_search_validation(env, payload):
    assert env.post("/api/saved-searches", json=payload).status_code == 400


# ---- reports + admin -----------------------------------------------------
@pytest.fixture
def world(make_app):
    app = make_app([FakeSource("fake", flights_for)])
    user, admin = app.test_client(), app.test_client()
    signup(user)
    assert admin.post("/api/login", json={"email": ADMIN["ADMIN_EMAIL"], "password": ADMIN["ADMIN_PASSWORD"]}).status_code == 200
    ids = {f["flight_num"]: f["flight_id"] for f in search(user).get_json()["flights"]}
    return user, admin, ids


def test_report_create_and_validation(world):
    user, admin, ids = world
    r = user.post("/api/reports", json={"flight_id": ids["A1"], "reason": "price is wrong"})
    assert r.status_code == 201
    dup = user.post("/api/reports", json={"flight_id": ids["A1"]}).get_json()
    assert dup["duplicate"] is True and dup["report_id"] == r.get_json()["report_id"]
    assert user.post("/api/reports", json={"flight_id": 9999}).status_code == 404
    assert user.post("/api/reports", json={}).status_code == 400
    rows = admin.get("/api/admin/reports").get_json()["reports"]
    assert len(rows) == 1 and rows[0]["reason"] == "price is wrong" and rows[0]["status"] == "open"
    assert rows[0]["reporter"] == "user@example.com" and rows[0]["flight_num"] == "A1"


def test_admin_dismiss_keeps_flight_visible(world):
    user, admin, ids = world
    rid = user.post("/api/reports", json={"flight_id": ids["A1"]}).get_json()["report_id"]
    assert admin.post(f"/api/admin/reports/{rid}", json={"action": "dismiss"}).status_code == 200
    assert admin.get("/api/admin/reports?status=dismissed").get_json()["reports"][0]["report_id"] == rid
    assert admin.get("/api/admin/reports?status=open").get_json()["reports"] == []
    assert "A1" in nums(search(user))


def test_admin_remove_hides_flight_and_closes_related_reports(world):
    user, admin, ids = world
    other = admin.application.test_client()
    signup(other, "o@example.com")
    r1 = user.post("/api/reports", json={"flight_id": ids["A1"]}).get_json()["report_id"]
    other.post("/api/reports", json={"flight_id": ids["A1"]})
    user.post("/api/reports", json={"flight_id": ids["B1"]})
    assert admin.post(f"/api/admin/reports/{r1}", json={"action": "remove"}).status_code == 200
    assert "A1" not in nums(search(user))
    statuses = {(r["flight_num"], r["status"]) for r in admin.get("/api/admin/reports").get_json()["reports"]}
    assert statuses == {("A1", "removed"), ("B1", "open")}
    # still hidden after the source returns it again
    assert "A1" not in nums(search(user))
    assert admin.post(f"/api/admin/reports/{r1}", json={"action": "explode"}).status_code == 400
    assert admin.post("/api/admin/reports/999", json={"action": "dismiss"}).status_code == 404


def test_admin_delete_hides_flight(world):
    user, admin, ids = world
    assert admin.delete(f"/api/admin/flights/{ids['C1']}").status_code == 200
    assert "C1" not in nums(search(user))
    assert admin.delete("/api/admin/flights/9999").status_code == 404
    rows = admin.get("/api/admin/flights").get_json()["flights"]
    assert next(f for f in rows if f["flight_num"] == "C1")["hidden"] == 1  # soft delete


def test_admin_edit_flight(world):
    user, admin, ids = world
    r = admin.patch(f"/api/admin/flights/{ids['A1']}", json={"airline": "Renamed Air", "stops": 1})
    assert r.status_code == 200 and r.get_json()["flight"]["airline"] == "Renamed Air"
    f = next(f for f in search(user).get_json()["flights"] if f["flight_num"] == "A1")
    assert f["airline"] == "Renamed Air" and f["stops"] == 1  # edits survive the re-collect
    for bad in ({"price": 1}, {"stops": "x"}, {"stops": -2}, {"cabin": "coach"}, {"hidden": 2}):
        assert admin.patch(f"/api/admin/flights/{ids['A1']}", json=bad).status_code == 400, bad
    assert admin.patch(f"/api/admin/flights/{ids['A1']}", json={"hidden": 1}).status_code == 200
    assert "A1" not in nums(search(user))
    assert admin.patch("/api/admin/flights/9999", json={"airline": "x"}).status_code == 404


def test_admin_price_data_and_record_delete(world):
    user, admin, ids = world
    rows = admin.get("/api/admin/flights").get_json()["flights"]
    a1 = next(f for f in rows if f["flight_num"] == "A1")
    assert a1["latest_price_cents"] == 30000 and a1["records"] == 1
    rec = user.get(f"/api/flights/{ids['A1']}/history").get_json()["points"][0]["rec_id"]
    assert user.delete(f"/api/admin/price-records/{rec}").status_code == 403
    assert admin.delete(f"/api/admin/price-records/{rec}").status_code == 200
    assert admin.delete(f"/api/admin/price-records/{rec}").status_code == 404
    assert user.get(f"/api/flights/{ids['A1']}/history").get_json()["points"] == []


def test_health_and_index(make_app):
    c = make_app([FakeSource("fake")]).test_client()
    assert c.get("/api/health").get_json() == {"ok": True, "sources": ["fake"]}
    assert c.get("/").status_code == 200 and b"<html" in c.get("/").data
    assert c.get("/api/nope").status_code == 404 and "error" in c.get("/api/nope").get_json()
