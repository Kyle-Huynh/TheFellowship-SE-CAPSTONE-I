import functools

import pytest
from werkzeug.security import generate_password_hash

from fa_helpers import NOW, Clock, FakeMailer
from flightagg import auth
from flightagg.app import create_app
from flightagg.db import connect, init_db

ADMIN = {"ADMIN_EMAIL": "admin@example.com", "ADMIN_PASSWORD": "admin-pass-123"}


@pytest.fixture
def db_path(tmp_path):
    p = str(tmp_path / "fa.db")
    init_db(p)
    return p


@pytest.fixture
def conn(db_path):
    c = connect(db_path)
    yield c
    c.close()


@pytest.fixture
def clock():
    return Clock(NOW)


@pytest.fixture
def mailer():
    return FakeMailer()


@pytest.fixture
def make_app(db_path, mailer, clock):
    def _make(sources, **kw):
        kw.setdefault("env", dict(ADMIN))
        kw.setdefault("collector_opts", {"backoff": 0})
        kw.setdefault("mailer", mailer)
        return create_app(db_path, sources=sources, testing=True, clock=clock, **kw)
    return _make



@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch):
    """Same salted werkzeug hashing, but cheap iterations so the suite stays fast."""
    monkeypatch.setattr(auth, "generate_password_hash",
                        functools.partial(generate_password_hash, method="pbkdf2:sha256:1000"))
