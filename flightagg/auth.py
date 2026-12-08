"""Accounts, password hashing and password reset (all take an open sqlite conn)."""
import hashlib
import math
import re
import secrets
import threading

from werkzeug.security import check_password_hash, generate_password_hash

MIN_PASSWORD = 8
RESET_TTL = 3600
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DUMMY_HASH = generate_password_hash("dummy-password")


class AuthError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class RateLimiter:
    """At most `limit` attempts per key within `window` seconds. In memory: per process, empty after a restart."""

    def __init__(self, limit, window, clock):
        self.limit, self.window, self.clock = limit, window, clock
        self._hits, self._lock = {}, threading.Lock()

    def hit(self, key):
        """Count one attempt, or raise a 429 AuthError. Counting up front keeps parallel requests under the limit."""
        with self._lock:
            now = self.clock()
            if len(self._hits) > 1000:  # forget idle keys so made-up emails cannot grow memory forever
                self._hits = {k: v for k, v in self._hits.items() if now - v[-1] < self.window}
            recent = [t for t in self._hits.get(key, ()) if now - t < self.window]
            if len(recent) >= self.limit:
                wait = math.ceil((recent[0] + self.window - now) / 60)
                raise AuthError(f"too many attempts, try again in {wait} minute{'s' if wait > 1 else ''}", 429)
            self._hits[key] = recent + [now]

    def clear(self, key):
        with self._lock:
            self._hits.pop(key, None)


def _check_password(password):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise AuthError(f"password must be at least {MIN_PASSWORD} characters")
    if len(password) > 200:
        raise AuthError("password too long")


def _norm_email(email):
    email = (email or "").strip().lower() if isinstance(email, str) else ""
    if not EMAIL_RE.match(email):
        raise AuthError("a valid email is required")
    return email


def public(user):
    return {k: user[k] for k in ("user_id", "email", "name", "phone", "role")}


def register(conn, email, password, name="", phone="", now=0, role="user"):
    email = _norm_email(email)
    _check_password(password)
    if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
        raise AuthError("email already registered", 409)
    cur = conn.execute(
        "INSERT INTO users(email, password_hash, name, phone, role, created_ts) VALUES(?,?,?,?,?,?)",
        (email, generate_password_hash(password), str(name or "")[:100], str(phone or "")[:40], role, int(now)))
    conn.commit()
    return conn.execute("SELECT * FROM users WHERE user_id=?", (cur.lastrowid,)).fetchone()


def authenticate(conn, email, password):
    """Return the user row, or None (same cost whether or not the email exists)."""
    row = conn.execute("SELECT * FROM users WHERE email=?", ((email or "").strip().lower()
                                                            if isinstance(email, str) else "",)).fetchone()
    ok = check_password_hash(row["password_hash"] if row else _DUMMY_HASH,
                             password if isinstance(password, str) else "")
    return row if row and ok else None


def seed_admin(conn, email, password, now=0):
    email = _norm_email(email)
    row = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if row:
        conn.execute("UPDATE users SET role='admin' WHERE user_id=?", (row["user_id"],))
        conn.commit()
        return
    register(conn, email, password, name="Admin", now=now, role="admin")


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_reset(conn, email, now):
    """Return (user, raw_token) for a known email, else None. Only the digest is stored."""
    user = conn.execute("SELECT * FROM users WHERE email=?", ((email or "").strip().lower()
                                                             if isinstance(email, str) else "",)).fetchone()
    if not user:
        return None
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO password_resets(token, user_id, expires_ts) VALUES(?,?,?)",
                 (_digest(token), user["user_id"], int(now) + RESET_TTL))
    conn.commit()
    return user, token


def confirm_reset(conn, token, password, now):
    _check_password(password)
    row = conn.execute("SELECT * FROM password_resets WHERE token=?",
                       (_digest(token) if isinstance(token, str) else "",)).fetchone()
    if not row or row["used"] or row["expires_ts"] < now:
        raise AuthError("reset link is invalid or expired")
    conn.execute("UPDATE users SET password_hash=? WHERE user_id=?",
                 (generate_password_hash(password), row["user_id"]))
    conn.execute("UPDATE password_resets SET used=1 WHERE user_id=?", (row["user_id"],))
    conn.commit()
