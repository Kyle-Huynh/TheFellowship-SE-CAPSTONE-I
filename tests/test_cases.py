"""The test cases from section 6 of the project document, one test per row, in the same order.

Run from the repo root: python -m pytest tests -q
Everything is local: demo flights, a temporary database and a fake mailer.
"""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import pytest

from flightagg.app import create_app
from flightagg.sources.demo import DemoSource

# A fixed "now", so the demo flights and prices are the same on every run.
NOW = datetime(2026, 11, 1, 12, tzinfo=timezone.utc).timestamp()
TODAY = datetime.fromtimestamp(NOW, timezone.utc).date()
DAY = (TODAY + timedelta(days=30)).isoformat()
WEEK_LATER = (TODAY + timedelta(days=37)).isoformat()
SEARCH = f"/api/search?origin=JFK&dest=LHR&date={DAY}"

USER = {"email": "student@example.com", "password": "Passw0rd!234"}
ADMIN = {"email": "admin@example.com", "password": "AdminPass123!"}
NEW_PASSWORD = "Different!Pass99"


# ---- shared setup -----------------------------------------------------------
class FakeMailer:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, body):
        self.sent.append({"to": to, "subject": subject, "body": body})


@pytest.fixture
def mailer():
    return FakeMailer()


@pytest.fixture
def app(tmp_path, mailer):
    return create_app(str(tmp_path / "test.db"), sources=[DemoSource(clock=lambda: NOW)], mailer=mailer,
                      testing=True, clock=lambda: NOW,
                      env={"ADMIN_EMAIL": ADMIN["email"], "ADMIN_PASSWORD": ADMIN["password"]})


@pytest.fixture
def anon(app):
    """A visitor who is not signed in."""
    return app.test_client()


@pytest.fixture
def user(app):
    """A newly registered, signed-in user."""
    client = app.test_client()
    assert client.post("/api/register", json=USER).status_code == 201
    return client


@pytest.fixture
def admin(app):
    client = app.test_client()
    assert client.post("/api/login", json=ADMIN).status_code == 200
    return client


@pytest.fixture
def flights(user):
    """The results of one JFK to LHR search (this also stores them in the database)."""
    return user.get(SEARCH).get_json()["flights"]


@pytest.fixture
def flight_id(flights):
    return flights[0]["flight_id"]


@pytest.fixture
def route_id(user):
    """A saved JFK to LHR route."""
    response = user.post("/api/saved-searches", json={"origin": "JFK", "dest": "LHR", "max_price": 1})
    return response.get_json()["search"]["search_id"]


@pytest.fixture
def tracked_id(user, flight_id):
    """One flight tracked with a target price far above its fare."""
    response = user.post("/api/saved-searches", json={"flight_id": flight_id, "max_price": 100000})
    return response.get_json()["search"]["search_id"]


@pytest.fixture
def report_id(user, flight_id):
    response = user.post("/api/reports", json={"flight_id": flight_id, "reason": "wrong price"})
    return response.get_json()["report_id"]


@pytest.fixture
def reset_token(anon, user, mailer):
    """The token inside the password reset email."""
    anon.post("/api/password-reset/request", json={"email": USER["email"]})
    return re.search(r"#reset=([\w\-]+)", mailer.sent[-1]["body"]).group(1)


def saved_searches(client):
    return {s["search_id"]: s for s in client.get("/api/saved-searches").get_json()["searches"]}


def report_status(admin, report_id):
    reports = admin.get("/api/admin/reports").get_json()["reports"]
    return {r["report_id"]: r["status"] for r in reports}.get(report_id)


# ---- Register Account -------------------------------------------------------
def test_sign_up_with_new_email_creates_account(anon):
    """Sign up with a new email and password: the account is created."""
    response = anon.post("/api/register", json=USER)
    assert response.status_code == 201
    assert response.get_json()["user"]["email"] == USER["email"]


def test_sign_up_with_same_email_is_refused(user, anon):
    """Sign up again with the same email: sign-up is refused."""
    assert anon.post("/api/register", json=USER).status_code == 409


# ---- Login / Logout ---------------------------------------------------------
def test_search_without_signing_in_is_blocked(anon):
    """Search for flights without signing in: the search is blocked."""
    assert anon.get(SEARCH).status_code == 401


def test_search_after_sign_out_is_blocked(user):
    """Sign out, then try to search again: the search is blocked."""
    assert user.post("/api/logout", json={}).status_code == 200
    assert user.get(SEARCH).status_code == 401


def test_sign_in_with_wrong_password_is_refused(user, anon):
    """Sign in with the right email but wrong password: sign-in is refused."""
    response = anon.post("/api/login", json={**USER, "password": "wrong-password-1"})
    assert response.status_code == 401
    assert anon.get(SEARCH).status_code == 401


def test_sign_in_with_right_password_works(user, anon):
    """Sign in with the right email and password: the user is signed in."""
    assert anon.post("/api/login", json=USER).status_code == 200
    assert anon.get("/api/me").get_json()["user"]["email"] == USER["email"]


def test_admin_sign_in_gives_admin_role(anon):
    """Sign in with the admin email and password: signed in as admin."""
    response = anon.post("/api/login", json=ADMIN)
    assert response.status_code == 200
    assert response.get_json()["user"]["role"] == "admin"


# ---- Reset Login Information ------------------------------------------------
def test_password_reset_request_emails_a_link(user, anon, mailer):
    """Request a password reset for an existing account: a reset link is emailed."""
    assert anon.post("/api/password-reset/request", json={"email": USER["email"]}).status_code == 200
    assert [m["to"] for m in mailer.sent] == [USER["email"]]
    assert "#reset=" in mailer.sent[0]["body"]


def test_reset_link_sets_new_password(anon, reset_token):
    """Use the reset link to set a new password and sign in: sign-in works."""
    response = anon.post("/api/password-reset/confirm", json={"token": reset_token, "password": NEW_PASSWORD})
    assert response.status_code == 200
    assert anon.post("/api/login", json={**USER, "password": NEW_PASSWORD}).status_code == 200


def test_reset_link_cannot_be_used_twice(anon, reset_token):
    """Use the same reset link a second time: the link is refused."""
    body = {"token": reset_token, "password": NEW_PASSWORD}
    assert anon.post("/api/password-reset/confirm", json=body).status_code == 200
    assert anon.post("/api/password-reset/confirm", json=body).status_code == 400


# ---- Filter Flights ---------------------------------------------------------
def test_one_way_search_lists_flights(user):
    """Search JFK to LHR, one way, 30 days from now: a list of flights appears."""
    response = user.get(SEARCH)
    assert response.status_code == 200
    found = response.get_json()["flights"]
    assert found
    assert all((f["origin"], f["dest"], f["departure"][:10]) == ("JFK", "LHR", DAY) for f in found)


def test_round_trip_search_lists_both_directions(user):
    """Search JFK to LHR round trip, returning a week later: flights for both directions appear."""
    data = user.get(f"{SEARCH}&trip_type=round&return_date={WEEK_LATER}").get_json()
    assert data["flights"] and data["return_flights"]
    assert all((f["origin"], f["departure"][:10]) == ("JFK", DAY) for f in data["flights"])
    assert all((f["origin"], f["departure"][:10]) == ("LHR", WEEK_LATER) for f in data["return_flights"])


def test_sort_by_price_puts_cheapest_first(user):
    """Sort the results by price: cheapest flight is first."""
    prices = [f["price"] for f in user.get(SEARCH + "&sort=price").get_json()["flights"]]
    assert len(prices) > 1
    assert prices == sorted(prices)


def test_sort_by_trip_length_puts_shortest_first(user):
    """Sort the results by trip length: shortest flight is first."""
    minutes = [f["duration_min"] for f in user.get(SEARCH + "&sort=duration").get_json()["flights"]]
    assert len(set(minutes)) > 1
    assert minutes == sorted(minutes)


def test_nonstop_filter_hides_flights_with_stops(user, flights):
    """Filter results to nonstop only: no flight with a stop is shown."""
    assert any(f["stops"] > 0 for f in flights)
    shown = user.get(SEARCH + "&stops=0").get_json()["flights"]
    assert shown
    assert all(f["stops"] == 0 for f in shown)


def test_airline_filter_shows_only_that_airline(user, flights):
    """Filter results to one airline: only that airline is shown."""
    airline = flights[0]["airline"]
    assert any(f["airline"] != airline for f in flights)
    shown = user.get(f"{SEARCH}&airlines={quote(airline)}").get_json()["flights"]
    assert shown
    assert all(f["airline"] == airline for f in shown)


def test_maximum_price_filter_hides_dearer_flights(user, flights):
    """Set a maximum price filter: no flight above that price is shown."""
    prices = sorted(f["price"] for f in flights)
    limit = prices[len(prices) // 2]
    assert prices[-1] > limit
    shown = user.get(f"{SEARCH}&max_price={limit}").get_json()["flights"]
    assert shown
    assert all(f["price"] <= limit for f in shown)


# ---- View Flight Information ------------------------------------------------
def test_flight_details_show_price_times_stops_and_policies(flights):
    """Open one flight's details: price, times, stops and policies are shown."""
    # the demo data leaves some airlines without policies, so pick one that has them
    flight = next(f for f in flights if not f["policy_unavailable"])
    assert flight["price"] > 0
    assert flight["departure"] < flight["arrival"]
    assert flight["stops"] >= 0
    assert flight["carry_on"] and flight["cancellation"] and flight["pets"]


def test_price_history_shows_past_prices_with_dates(user, flight_id):
    """Open that flight's price history: past prices with dates are shown."""
    response = user.get(f"/api/flights/{flight_id}/history")
    assert response.status_code == 200
    history = response.get_json()
    assert any(point["ts"] < NOW for point in history["points"])
    assert all(point["price"] > 0 for point in history["points"])
    assert len(history["daily"]) > 1 and all(day["date"] for day in history["daily"])


# ---- Redirect to Airline ----------------------------------------------------
def test_booking_link_points_to_airline_site(user, flights):
    """Ask for a flight's booking link: a link to the airline's site is given."""
    flight = flights[0]
    response = user.get(f"/api/flights/{flight['flight_id']}/booking")
    assert response.status_code == 200
    link = response.get_json()["options"][0]["url"]
    # demo airlines have made-up addresses such as https://www.skyline-air.example.com/...
    assert link.startswith(f"https://www.{flight['airline'].lower().replace(' ', '-')}.")


# ---- Track Flight -----------------------------------------------------------
def test_track_one_flight_saves_that_exact_flight(user, flight_id):
    """Track one specific flight with a $100,000 target price: it is saved for that exact flight."""
    response = user.post("/api/saved-searches", json={"flight_id": flight_id, "max_price": 100000})
    assert response.status_code == 201
    search_id = response.get_json()["search"]["search_id"]
    assert saved_searches(user)[search_id]["flight_id"] == flight_id


# ---- Track Flights by Category ----------------------------------------------
def test_track_a_route_saves_it(user):
    """Track any JFK to LHR flight with a $1 target price: the route is saved."""
    response = user.post("/api/saved-searches", json={"origin": "JFK", "dest": "LHR", "max_price": 1})
    assert response.status_code == 201
    saved = saved_searches(user)[response.get_json()["search"]["search_id"]]
    assert (saved["origin"], saved["dest"], saved["max_price"], saved["flight_id"]) == ("JFK", "LHR", 1, None)


def test_track_same_start_and_end_is_refused(user):
    """Try to track JFK to JFK: it is refused."""
    response = user.post("/api/saved-searches", json={"origin": "JFK", "dest": "JFK", "max_price": 100})
    assert response.status_code == 400
    assert not saved_searches(user)


def test_track_with_end_date_before_start_date_is_refused(user):
    """Try to track a route with end date before start date: it is refused."""
    response = user.post("/api/saved-searches", json={"origin": "JFK", "dest": "LHR", "max_price": 100,
                                                      "date_from": WEEK_LATER, "date_to": DAY})
    assert response.status_code == 400
    assert not saved_searches(user)


def test_pause_saved_search_shows_as_paused(user, mailer):
    """Pause a saved search: it shows as paused."""
    response = user.post("/api/saved-searches", json={"origin": "JFK", "dest": "LHR", "max_price": 100000})
    sid = response.get_json()["search"]["search_id"]
    assert user.patch(f"/api/saved-searches/{sid}", json={"active": False}).status_code == 200
    assert not saved_searches(user)[sid]["active"]
    user.get(SEARCH)
    assert not mailer.sent  # paused: no email
    user.patch(f"/api/saved-searches/{sid}", json={"active": True})
    user.get(SEARCH)
    assert mailer.sent  # turned back on: the route alert is sent


def test_delete_saved_search_removes_it(user, route_id):
    """Delete a saved search: it is gone from the list."""
    assert user.delete(f"/api/saved-searches/{route_id}").status_code == 200
    assert route_id not in saved_searches(user)


# ---- Send Flight Information ------------------------------------------------
def test_search_under_target_sends_exactly_one_alert(user, flights, tracked_id, mailer):
    """Search again when a tracked flight is under its target price: exactly one alert email is sent."""
    # a second flight whose target is far below its fare must stay quiet
    user.post("/api/saved-searches", json={"flight_id": flights[1]["flight_id"], "max_price": 1})
    user.get(SEARCH)
    user.get(SEARCH)  # the same price a second time must not send a second email
    assert [m["to"] for m in mailer.sent] == [USER["email"]]
    assert mailer.sent[0]["subject"].startswith("Price drop:")


def test_unsubscribe_link_turns_alerts_off(user, anon, tracked_id, mailer):
    """Click the unsubscribe link in the alert email: alerts for it are turned off."""
    user.get(SEARCH)
    link = re.search(r"/api/alerts/unsubscribe/[\w\-]+", mailer.sent[0]["body"]).group(0)
    assert anon.get(link).status_code == 200
    assert not saved_searches(user)[tracked_id]["active"]


# ---- Report Invalid Information ---------------------------------------------
def test_report_with_reason_is_saved(user, admin, flight_id):
    """Report a flight with reason 'wrong price': the report is saved."""
    response = user.post("/api/reports", json={"flight_id": flight_id, "reason": "wrong price"})
    assert response.status_code == 201
    saved = admin.get("/api/admin/reports").get_json()["reports"]
    assert [(r["flight_id"], r["reason"], r["status"]) for r in saved] == [(flight_id, "wrong price", "open")]


# ---- Manage Flight Data -----------------------------------------------------
def test_normal_user_cannot_open_admin_flight_data(user):
    """Try to open admin flight data as a normal user: access is refused."""
    assert user.get("/api/admin/flights").status_code == 403


def test_admin_sees_stored_flights(admin, flights):
    """Open the list of stored flights as admin: the flights are listed."""
    response = admin.get("/api/admin/flights")
    assert response.status_code == 200
    listed = {f["flight_id"] for f in response.get_json()["flights"]}
    assert {f["flight_id"] for f in flights} <= listed


def test_admin_can_change_airline_name(user, admin, flight_id):
    """Change a flight's airline name to 'Edited Air' as admin: the new name is saved."""
    assert admin.patch(f"/api/admin/flights/{flight_id}", json={"airline": "Edited Air"}).status_code == 200
    shown = {f["flight_id"]: f["airline"] for f in user.get(SEARCH).get_json()["flights"]}
    assert shown[flight_id] == "Edited Air"


def test_admin_blank_airline_name_gives_error(admin, flight_id):
    """Save a flight with a blank airline name as admin: an error message, no crash."""
    for blank in ("", None):
        response = admin.patch(f"/api/admin/flights/{flight_id}", json={"airline": blank})
        assert response.status_code == 400
        assert response.get_json()["error"]


def test_admin_huge_number_of_stops_gives_error(admin, flight_id):
    """Enter a huge number of stops as admin: an error message, no crash."""
    response = admin.patch(f"/api/admin/flights/{flight_id}", json={"stops": 10 ** 30})
    assert response.status_code == 400
    assert response.get_json()["error"]


def test_admin_can_delete_a_price_record(user, admin, flight_id):
    """Delete one bad price record as admin: it is gone from the price history."""
    url = f"/api/flights/{flight_id}/history"
    record = user.get(url).get_json()["points"][0]["rec_id"]
    assert admin.delete(f"/api/admin/price-records/{record}").status_code == 200
    assert record not in [point["rec_id"] for point in user.get(url).get_json()["points"]]


# ---- Manage User Reports ----------------------------------------------------
def test_admin_dismiss_closes_report(admin, report_id):
    """Dismiss a user's report as admin: the report is closed."""
    assert report_status(admin, report_id) == "open"
    assert admin.post(f"/api/admin/reports/{report_id}", json={"action": "dismiss"}).status_code == 200
    assert report_status(admin, report_id) == "dismissed"


def test_admin_remove_hides_flight_from_search(user, admin, flight_id, report_id):
    """Remove a reported flight as admin: the flight no longer shows in search."""
    assert admin.post(f"/api/admin/reports/{report_id}", json={"action": "remove"}).status_code == 200
    shown = [f["flight_id"] for f in user.get(SEARCH).get_json()["flights"]]
    assert shown and flight_id not in shown
