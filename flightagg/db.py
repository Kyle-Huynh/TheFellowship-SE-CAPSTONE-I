"""SQLite schema, connection helper and the small API-cache/quota store.

All SQL lives in this module plus the collector/alerts/auth/app modules; a
database swap touches `connect`, `SCHEMA` and `ApiStore` here.
"""
import sqlite3
import threading
from contextlib import closing

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  user_id INTEGER PRIMARY KEY,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password_hash TEXT NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  phone TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user','admin')),
  created_ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS password_resets(
  reset_id INTEGER PRIMARY KEY,
  token TEXT NOT NULL UNIQUE,            -- sha256 of the emailed token
  user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  expires_ts INTEGER NOT NULL,
  used INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS flights(
  flight_id INTEGER PRIMARY KEY,
  flight_num TEXT NOT NULL, airline TEXT NOT NULL,
  origin TEXT NOT NULL, dest TEXT NOT NULL,
  d_ts INTEGER NOT NULL, a_ts INTEGER NOT NULL,
  stops INTEGER NOT NULL DEFAULT 0,
  cabin TEXT NOT NULL DEFAULT 'economy',
  carry_on TEXT, cancellation TEXT, pets TEXT,
  url TEXT NOT NULL DEFAULT '',
  hidden INTEGER NOT NULL DEFAULT 0,
  airline_logo TEXT, booking_token TEXT,
  duration_min INTEGER,                  -- NULL: use a_ts - d_ts
  admin_edited TEXT NOT NULL DEFAULT '', -- comma list of fields a price refresh must leave alone
  UNIQUE(flight_num, origin, dest, d_ts, cabin));
CREATE INDEX IF NOT EXISTS ix_flights_route ON flights(origin, dest, d_ts);
CREATE TABLE IF NOT EXISTS price_records(
  rec_id INTEGER PRIMARY KEY,
  flight_id INTEGER NOT NULL REFERENCES flights(flight_id) ON DELETE CASCADE,
  ts INTEGER NOT NULL, price_cents INTEGER NOT NULL,
  currency TEXT NOT NULL DEFAULT 'USD', website TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_prices_flight ON price_records(flight_id, ts);
CREATE TABLE IF NOT EXISTS saved_searches(
  search_id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  origin TEXT NOT NULL, dest TEXT NOT NULL,
  date_from TEXT, date_to TEXT,
  max_price_cents INTEGER NOT NULL,
  airline TEXT, max_stops INTEGER,
  cabin TEXT NOT NULL DEFAULT 'economy',
  passengers INTEGER NOT NULL DEFAULT 1,
  trip_type TEXT NOT NULL DEFAULT 'oneway',
  active INTEGER NOT NULL DEFAULT 1,
  unsub_token TEXT NOT NULL UNIQUE,
  created_ts INTEGER NOT NULL,
  flight_id INTEGER REFERENCES flights(flight_id) ON DELETE CASCADE);  -- NULL: track the whole route
CREATE TABLE IF NOT EXISTS alerts(
  alert_id INTEGER PRIMARY KEY,
  search_id INTEGER NOT NULL REFERENCES saved_searches(search_id) ON DELETE CASCADE,
  flight_id INTEGER NOT NULL REFERENCES flights(flight_id) ON DELETE CASCADE,
  price_cents INTEGER NOT NULL, ts INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ix_alerts_search ON alerts(search_id, flight_id);
CREATE TABLE IF NOT EXISTS reports(
  report_id INTEGER PRIMARY KEY,
  flight_id INTEGER NOT NULL REFERENCES flights(flight_id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  reason TEXT NOT NULL DEFAULT '', ts INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','dismissed','removed')));
CREATE TABLE IF NOT EXISTS api_cache(
  source TEXT NOT NULL, cache_key TEXT NOT NULL,
  ts INTEGER NOT NULL, payload TEXT NOT NULL,
  PRIMARY KEY(source, cache_key));
CREATE TABLE IF NOT EXISTS api_usage(
  source TEXT NOT NULL, ym TEXT NOT NULL,
  calls INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(source, ym));
"""

# columns added after the first release: (table, column, definition); applied to existing databases
MIGRATIONS = [("flights", "airline_logo", "TEXT"), ("flights", "booking_token", "TEXT"),
              ("saved_searches", "flight_id", "INTEGER REFERENCES flights(flight_id) ON DELETE CASCADE"),
              ("flights", "duration_min", "INTEGER"), ("flights", "admin_edited", "TEXT NOT NULL DEFAULT ''")]


def connect(path):
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")  # safe with WAL; commits stop fsyncing every time
    return conn


def migrate(conn):
    for table, column, ddl in MIGRATIONS:
        if column not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def init_db(path):
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        migrate(conn)
        conn.commit()
    finally:
        conn.close()


class ApiStore:
    """Response cache + per-month call counter for quota-limited APIs.

    path=None keeps everything in process memory (tests, no-db use).
    """

    def __init__(self, path=None):
        self.path = path
        self._cache, self._usage, self._lock = {}, {}, threading.Lock()
        if path:
            init_db(path)

    def cache_get(self, source, key, max_age, now):
        """Cached payload text if younger than max_age seconds, else None."""
        if self.path is None:
            with self._lock:
                ts, payload = self._cache.get((source, key), (None, None))
        else:
            with closing(connect(self.path)) as c:
                row = c.execute("SELECT ts, payload FROM api_cache WHERE source=? AND cache_key=?",
                                (source, key)).fetchone()
            ts, payload = (row["ts"], row["payload"]) if row else (None, None)
        return payload if ts is not None and 0 <= now - ts < max_age else None

    def cache_put(self, source, key, payload, now):
        if self.path is None:
            with self._lock:
                self._cache[(source, key)] = (now, payload)
            return
        with closing(connect(self.path)) as c:
            c.execute("INSERT INTO api_cache(source, cache_key, ts, payload) VALUES(?,?,?,?) "
                      "ON CONFLICT(source, cache_key) DO UPDATE SET ts=excluded.ts, payload=excluded.payload",
                      (source, key, int(now), payload))
            c.commit()

    def usage(self, source, ym):
        if self.path is None:
            with self._lock:
                return self._usage.get((source, ym), 0)
        with closing(connect(self.path)) as c:
            row = c.execute("SELECT calls FROM api_usage WHERE source=? AND ym=?", (source, ym)).fetchone()
        return row["calls"] if row else 0

    def usage_incr(self, source, ym):
        if self.path is None:
            with self._lock:
                self._usage[(source, ym)] = self._usage.get((source, ym), 0) + 1
            return
        with closing(connect(self.path)) as c:
            c.execute("INSERT INTO api_usage(source, ym, calls) VALUES(?,?,1) "
                      "ON CONFLICT(source, ym) DO UPDATE SET calls=calls+1", (source, ym))
            c.commit()
