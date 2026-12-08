"""Fan a search out to all sources, clean the results, persist them."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from copy import deepcopy
from dataclasses import replace

from . import fx
from .airlines import safe_http_url
from .models import validate_raw

log = logging.getLogger(__name__)


def _fetch(source, q, retries, backoff, cancel=None):
    """One source, one query: 1 try + up to `retries` retries. `cancel` ends the retries once the search has answered."""
    cap = getattr(source, "max_dates", None)  # quota-limited sources only see N dates (see SearchQuery.dates)
    if cap and (q.date_to - q.date_from).days + 1 > cap:
        days = q.dates(cap)
        q = replace(q, date_from=min(days), date_to=max(days))
    cancel = cancel or threading.Event()
    for i in range(retries + 1):
        try:
            return source.search(q)
        except Exception as e:
            if i == retries or getattr(e, "permanent", False) or cancel.is_set():
                raise
            log.warning("source %s attempt %d failed: %s", source.name, i + 1, e)
            if cancel.wait(backoff * 2 ** i):  # search already answered: no more (metered) retries
                raise


def _clean(source, raws, q):
    """Return (usable [(raw, usd_cents)], dropped_count)."""
    good, dropped = [], 0
    for raw in raws:
        reason = validate_raw(raw)
        if not reason:
            try:
                cents = round(fx.convert(raw.price, raw.currency, "USD") * 100)
            except (ValueError, AttributeError):
                reason = "unsupported currency"
            else:
                if cents <= 0:
                    reason = "invalid price"
        if not reason and (str(raw.origin).strip().upper(), str(raw.dest).strip().upper()) != (q.origin, q.dest):
            reason = "route mismatch"
        if not reason and str(raw.cabin).lower() != q.cabin:
            reason = "cabin mismatch"
        if reason:
            dropped += 1
            log.info("dropped %s record: %s", source.name, reason)
            continue
        raw.flight_num, raw.airline = str(raw.flight_num).strip().upper(), str(raw.airline).strip()
        raw.origin, raw.dest, raw.cabin = q.origin, q.dest, str(raw.cabin).lower()
        raw.d_ts, raw.a_ts, raw.website = int(raw.d_ts), int(raw.a_ts), source.name
        raw.url = safe_http_url(raw.url) or ""
        logo = raw.airline_logo
        raw.airline_logo = logo if isinstance(logo, str) and logo.startswith("https://") else None
        raw.booking_token = raw.booking_token if isinstance(raw.booking_token, str) and raw.booking_token else None
        minutes = raw.duration_min
        raw.duration_min = minutes if type(minutes) is int and 0 < minutes < 100_000 else None
        good.append((raw, cents))
    return good, dropped


def _save(conn, raw, cents, now):
    conn.execute(
        """INSERT INTO flights(flight_num, airline, origin, dest, d_ts, a_ts, stops, cabin,
                               carry_on, cancellation, pets, url, airline_logo, booking_token, duration_min)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(flight_num, origin, dest, d_ts, cabin) DO UPDATE SET
             url=CASE WHEN instr(admin_edited, 'url') THEN url ELSE COALESCE(NULLIF(excluded.url, ''), url) END,
             airline_logo=COALESCE(excluded.airline_logo, airline_logo),
             booking_token=COALESCE(excluded.booking_token, booking_token),
             duration_min=COALESCE(excluded.duration_min, duration_min),
             carry_on=CASE WHEN instr(admin_edited, 'carry_on') THEN carry_on
                           ELSE COALESCE(excluded.carry_on, carry_on) END,
             cancellation=CASE WHEN instr(admin_edited, 'cancellation') THEN cancellation
                               ELSE COALESCE(excluded.cancellation, cancellation) END,
             pets=CASE WHEN instr(admin_edited, 'pets') THEN pets ELSE COALESCE(excluded.pets, pets) END""",
        (raw.flight_num, raw.airline, raw.origin, raw.dest, raw.d_ts, raw.a_ts, raw.stops,
         raw.cabin, raw.carry_on, raw.cancellation, raw.pets, raw.url, raw.airline_logo, raw.booking_token,
         raw.duration_min))
    row = conn.execute(
        "SELECT * FROM flights WHERE flight_num=? AND origin=? AND dest=? AND d_ts=? AND cabin=?",
        (raw.flight_num, raw.origin, raw.dest, raw.d_ts, raw.cabin)).fetchone()
    fid = row["flight_id"]
    last = conn.execute("SELECT price_cents, ts FROM price_records WHERE flight_id=? ORDER BY ts DESC, rec_id DESC LIMIT 1",
                        (fid,)).fetchone()
    if last is None:
        for ts, price in raw.history or ():  # backfill for brand-new flights
            try:
                c = round(fx.convert(float(price), raw.currency, "USD") * 100)
                if c > 0:
                    conn.execute("INSERT INTO price_records(flight_id, ts, price_cents, currency, website) "
                                 "VALUES(?,?,?,'USD',?)", (fid, int(ts), c, raw.website))
            except (TypeError, ValueError):
                continue
    # skip exact repeats within the hour so history does not balloon
    if last is None or last["price_cents"] != cents or now - last["ts"] >= 3600:
        conn.execute("INSERT INTO price_records(flight_id, ts, price_cents, currency, website) VALUES(?,?,?,'USD',?)",
                     (fid, int(now), cents, raw.website))
    return row


class ResultCache:
    """Short in-process cache of finished searches, keyed by (query, source names).

    Filters, sorts and currency are applied by the caller afterwards, so they never reach the key.
    Results where a source failed live for `partial_ttl` only, so a recovering source is picked up soon.
    """

    def __init__(self, ttl=90.0, partial_ttl=15.0, clock=time.monotonic, max_entries=64):
        self.ttl, self.partial_ttl, self.clock, self.max_entries = ttl, partial_ttl, clock, max_entries
        self._data, self._lock = {}, threading.Lock()

    def get(self, key):
        with self._lock:
            hit = self._data.get(key)
            if hit is None or self.clock() >= hit[0]:
                self._data.pop(key, None)
                return None
            return hit[1], deepcopy(hit[2])  # flights are read-only downstream; statuses get merged into

    def put(self, key, flights, status):
        if not self.ttl or not any(s["ok"] for s in status):
            return
        ttl = self.ttl if all(s["ok"] for s in status) else min(self.ttl, self.partial_ttl)
        with self._lock:
            if len(self._data) >= self.max_entries:
                now = self.clock()
                for k in [k for k, v in self._data.items() if v[0] <= now] or [next(iter(self._data))]:
                    del self._data[k]
            self._data[key] = (self.clock() + ttl, flights, deepcopy(status))

    def clear(self):
        with self._lock:
            self._data.clear()


def search_many(conn, sources, queries, *, retries=3, backoff=0.25, budget=10.0, now=time.time,
                cache=None, timing=None):
    """Run several queries (e.g. both legs of a round trip) against every source in ONE parallel fan-out.

    Up to `retries` retries per source and query after the first try, `budget` seconds overall (the wait ends as soon as
    every fetch has finished). Returns [(flights, source_status)] in query order. A failing or slow
    source only shows up in source_status; flights are USD-priced dicts (hidden listings excluded).
    `timing`, if given, is filled with wall-clock milliseconds per phase.
    """
    timing = {} if timing is None else timing
    names = tuple(s.name for s in sources)
    results, todo = [None] * len(queries), []
    for i, q in enumerate(queries):
        hit = cache.get((q, names)) if cache else None
        if hit:
            results[i] = hit
        else:
            todo.append(i)
    timing["cache_hits"] = len(queries) - len(todo)
    if not todo:
        return results

    t0 = time.perf_counter()
    cancel = threading.Event()
    ex = ThreadPoolExecutor(max_workers=max(1, len(sources) * len(todo)))
    futs = {i: [(s, ex.submit(_fetch, s, queries[i], retries, backoff, cancel)) for s in sources] for i in todo}
    # slow real APIs (e.g. SerpAPI Google Flights) may declare a longer `budget`
    budget = max([budget] + [getattr(s, "budget", 0) for s in sources])
    wait([f for fs in futs.values() for _, f in fs], timeout=budget)  # returns as soon as all are done
    cancel.set()
    ex.shutdown(wait=False, cancel_futures=True)
    t1 = time.perf_counter()

    staged = {}
    for i in todo:
        status, best = [], {}
        for source, fut in futs[i]:
            st = {"name": source.name, "ok": True, "error": None, "count": 0, "dropped": 0}
            status.append(st)
            if not fut.done():
                st.update(ok=False, error="timed out")
                continue
            try:
                raws = list(fut.result())
            except Exception as e:
                st.update(ok=False, error=str(e) or type(e).__name__)
                continue
            good, st["dropped"] = _clean(source, raws, queries[i])
            st["count"] = len(good)
            for raw, cents in good:
                key = (raw.flight_num, raw.origin, raw.dest, raw.d_ts, raw.cabin)
                if key not in best or cents < best[key][1]:  # dedupe: keep cheapest listing
                    best[key] = (raw, cents)
        staged[i] = (status, best)
    t2 = time.perf_counter()

    t = now()
    for i in todo:  # one transaction for every leg
        status, best = staged[i]
        flights = []
        for raw, cents in best.values():
            row = _save(conn, raw, cents, t)
            if not row["hidden"]:
                flights.append({**dict(row), "price_cents": cents, "website": raw.website})
        flights.sort(key=lambda f: (f["d_ts"], f["price_cents"]))
        results[i] = (flights, status)
    conn.commit()
    t3 = time.perf_counter()
    if cache:
        for i in todo:
            cache.put((queries[i], names), *results[i])
    timing.update(fetch_ms=(t1 - t0) * 1000, clean_ms=(t2 - t1) * 1000, save_ms=(t3 - t2) * 1000)
    return results


def search_all(conn, sources, q, **kw):
    """Single-query convenience wrapper around search_many: returns (flights, source_status)."""
    return search_many(conn, sources, [q], **kw)[0]
