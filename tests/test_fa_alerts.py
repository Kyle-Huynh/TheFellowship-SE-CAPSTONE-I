import pytest

from fa_helpers import FLIGHT_DAY, FakeSource, raw, signup
from flightagg.refresher import Refresher


@pytest.fixture
def setup(make_app, db_path, mailer, clock):
    price = [300.0]
    src = FakeSource("s", lambda q: [raw(price=price[0])])
    app = make_app([src])
    client = app.test_client()
    signup(client, "u@example.com")
    r = client.post("/api/saved-searches", json={
        "origin": "JFK", "dest": "LAX", "max_price": 250, "date_from": FLIGHT_DAY, "date_to": FLIGHT_DAY})
    assert r.status_code == 201
    ref = Refresher(db_path, [src], mailer, "http://app.test", clock=clock, collector_opts={"backoff": 0})
    return client, ref, price, r.get_json()["search"]["search_id"]


def test_alert_fires_once_per_price_drop(setup, mailer):
    client, ref, price, _ = setup
    ref.run_once()
    assert mailer.sent == []  # $300 is above the $250 limit

    price[0] = 240.0
    ref.run_once()
    assert len(mailer.sent) == 1
    mail = mailer.sent[0]
    assert mail["to"] == "u@example.com" and "$240.00" in mail["subject"]
    assert "JFK" in mail["body"] and "LAX" in mail["body"]
    assert "https://test-air.example/XX100" in mail["body"]
    assert "http://app.test/api/alerts/unsubscribe/" in mail["body"]

    ref.run_once()  # same price: no repeat
    assert len(mailer.sent) == 1

    price[0] = 230.0  # a further drop alerts again
    ref.run_once()
    assert len(mailer.sent) == 2 and "$230.00" in mailer.sent[1]["subject"]

    price[0] = 235.0  # rise, still under limit: already alerted at a lower price
    ref.run_once()
    assert len(mailer.sent) == 2


def test_unsubscribe_link_stops_alerts(setup, mailer, conn):
    client, ref, price, sid = setup
    price[0] = 200.0
    ref.run_once()
    token = mailer.sent[0]["body"].split("/api/alerts/unsubscribe/")[1].split()[0]
    anon = client.application.test_client()  # no login needed
    assert anon.get("/api/alerts/unsubscribe/not-a-token").status_code == 404
    assert anon.get(f"/api/alerts/unsubscribe/{token}").status_code == 200
    assert conn.execute("SELECT active FROM saved_searches WHERE search_id=?", (sid,)).fetchone()[0] == 0
    price[0] = 100.0
    ref.run_once()
    assert len(mailer.sent) == 1


def test_inactive_search_does_not_alert(setup, mailer):
    client, ref, price, sid = setup
    client.patch(f"/api/saved-searches/{sid}", json={"active": False})
    price[0] = 100.0
    ref.run_once()
    assert mailer.sent == []


@pytest.mark.parametrize("search", [
    {"airline": "Other Air"}, {"max_stops": -1}, {"date_from": "2026-12-01", "date_to": "2026-12-02"},
])
def test_non_matching_search_does_not_alert(setup, mailer, search, db_path):
    client, ref, price, sid = setup
    from flightagg.db import connect
    c = connect(db_path)
    c.execute("UPDATE saved_searches SET airline=?, max_stops=?, date_from=COALESCE(?, date_from), "
              "date_to=COALESCE(?, date_to) WHERE search_id=?",
              (search.get("airline"), search.get("max_stops"), search.get("date_from"), search.get("date_to"), sid))
    c.commit()
    c.close()
    price[0] = 100.0
    ref.run_once()
    # max_stops=-1 can never match; the others differ on airline or date window
    assert mailer.sent == []


def test_failed_email_is_retried_next_check(setup, mailer, db_path, clock):
    client, ref, price, _ = setup
    price[0] = 200.0
    good_send = mailer.send

    def broken(*a):
        raise OSError("smtp down")
    mailer.send = broken
    ref.run_once()
    assert mailer.sent == []
    mailer.send = good_send
    ref.run_once()
    assert len(mailer.sent) == 1


def test_search_request_also_triggers_alert(setup, mailer):
    client, ref, price, _ = setup
    price[0] = 210.0
    assert client.get(f"/api/search?origin=JFK&dest=LAX&date={FLIGHT_DAY}").status_code == 200
    assert len(mailer.sent) == 1


def test_refresher_survives_failing_source(db_path, mailer, clock, make_app):
    from fa_helpers import FakeSource
    from flightagg.sources.base import SourceError
    src = FakeSource("bad", error=SourceError("down"))
    c = make_app([src]).test_client()
    signup(c)
    c.post("/api/saved-searches", json={"origin": "JFK", "dest": "LAX", "max_price": 250})
    Refresher(db_path, [src], mailer, "http://x", clock=clock, collector_opts={"backoff": 0}).run_once()
    assert src.calls == 3 and mailer.sent == []
