import re

import pytest

from conftest import ADMIN
from fa_helpers import FakeSource, login, signup

ADMIN_ROUTES = [
    ("get", "/api/admin/flights"),
    ("delete", "/api/admin/price-records/1"),
    ("patch", "/api/admin/flights/1"),
    ("delete", "/api/admin/flights/1"),
    ("get", "/api/admin/reports"),
    ("post", "/api/admin/reports/1"),
]


@pytest.fixture
def client(make_app):
    return make_app([FakeSource()]).test_client()


def call(client, method, path):
    kw = {"json": {}} if method in ("post", "patch") else {}
    return getattr(client, method)(path, **kw)


def test_register_stores_salted_hash_not_plaintext(client, conn):
    signup(client, "A@Example.com", "hunter2hunter2")
    signup(client, "b@example.com", "hunter2hunter2")
    rows = conn.execute("SELECT email, password_hash FROM users WHERE role='user' ORDER BY user_id").fetchall()
    assert rows[0]["email"] == "a@example.com"
    for r in rows:
        assert "hunter2hunter2" not in r["password_hash"] and len(r["password_hash"]) > 40
    assert rows[0]["password_hash"] != rows[1]["password_hash"]  # salted


def test_register_validation(client):
    assert client.post("/api/register", json={"email": "nope", "password": "password-1"}).status_code == 400
    assert client.post("/api/register", json={"email": "a@b.co", "password": "short"}).status_code == 400
    signup(client, "dup@example.com")
    r = client.post("/api/register", json={"email": "DUP@example.com", "password": "password-1"})
    assert r.status_code == 409


def test_login_logout_me(client):
    signup(client, "u@example.com", "password-1")
    client.post("/api/logout", json={})
    assert client.get("/api/me").get_json()["user"] is None
    assert login(client, "u@example.com", "wrong-pass-1").status_code == 401
    assert login(client, "nobody@example.com", "password-1").status_code == 401
    r = login(client, "U@example.com", "password-1")
    assert r.status_code == 200 and "password" not in r.get_data(as_text=True)
    me = client.get("/api/me").get_json()["user"]
    assert me["email"] == "u@example.com" and me["role"] == "user"
    client.post("/api/logout", json={})
    assert client.get("/api/me").get_json()["user"] is None


def test_anonymous_gets_401(client):
    for method, path in [("get", "/api/search?origin=JFK&dest=LAX"), ("get", "/api/saved-searches"),
                         ("post", "/api/saved-searches"), ("post", "/api/reports"),
                         ("get", "/api/flights/1/history")] + ADMIN_ROUTES:
        assert call(client, method, path).status_code == 401, (method, path)


def test_admin_routes_forbidden_for_users(client):
    signup(client)
    for method, path in ADMIN_ROUTES:
        assert call(client, method, path).status_code == 403, (method, path)


def test_admin_seeded_from_env_can_use_admin_routes(client):
    assert login(client, ADMIN["ADMIN_EMAIL"], ADMIN["ADMIN_PASSWORD"]).status_code == 200
    assert client.get("/api/me").get_json()["user"]["role"] == "admin"
    assert client.get("/api/admin/flights").status_code == 200
    assert client.get("/api/admin/reports").status_code == 200


def test_post_requires_json(client):
    r = client.post("/api/register", data="email=a@b.co&password=password-1",
                    content_type="application/x-www-form-urlencoded")
    assert r.status_code == 415


def test_session_cookie_flags(client):
    r = signup(client)
    cookie = r.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie


def test_password_reset_flow(make_app, mailer, clock, conn):
    c = make_app([FakeSource()]).test_client()
    signup(c, "u@example.com", "old-password-1")
    c.post("/api/logout", json={})

    # unknown email: same 200, no mail
    r = c.post("/api/password-reset/request", json={"email": "ghost@example.com"})
    assert r.status_code == 200 and mailer.sent == []

    assert c.post("/api/password-reset/request", json={"email": "U@example.com"}).status_code == 200
    assert len(mailer.sent) == 1 and mailer.sent[0]["to"] == "u@example.com"
    token = re.search(r"#reset=(\S+)", mailer.sent[0]["body"]).group(1)
    stored = [r[0] for r in conn.execute("SELECT token FROM password_resets")]
    assert token not in stored  # only a digest is stored

    assert c.post("/api/password-reset/confirm", json={"token": "bogus", "password": "new-password-1"}).status_code == 400
    assert c.post("/api/password-reset/confirm", json={"token": token, "password": "short"}).status_code == 400
    assert c.post("/api/password-reset/confirm", json={"token": token, "password": "new-password-1"}).status_code == 200

    assert login(c, "u@example.com", "old-password-1").status_code == 401
    assert login(c, "u@example.com", "new-password-1").status_code == 200
    # single use
    assert c.post("/api/password-reset/confirm", json={"token": token, "password": "third-password-1"}).status_code == 400


def test_password_reset_token_expires(make_app, mailer, clock):
    c = make_app([FakeSource()]).test_client()
    signup(c, "u@example.com")
    c.post("/api/password-reset/request", json={"email": "u@example.com"})
    token = re.search(r"#reset=(\S+)", mailer.sent[0]["body"]).group(1)
    clock.t += 3601
    r = c.post("/api/password-reset/confirm", json={"token": token, "password": "new-password-1"})
    assert r.status_code == 400
