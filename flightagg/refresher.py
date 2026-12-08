"""Background refresh: re-run searches for active saved searches, then fire alerts."""
import logging
import threading
import time
from datetime import date, datetime, timedelta

from .alerts import check_alerts
from .collector import search_all
from .db import connect
from .models import SearchQuery

log = logging.getLogger(__name__)


class Refresher:
    def __init__(self, db_path, sources, mailer, base_url, minutes=15, clock=time.time, collector_opts=None):
        self.db_path, self.sources, self.mailer, self.base_url = db_path, sources, mailer, base_url
        self.interval, self.clock, self.opts = minutes * 60, clock, collector_opts or {}
        self._stop = threading.Event()

    def run_once(self):
        """One check cycle. Returns the number of alerts sent."""
        # quota-limited sources (e.g. serpapi) sit out a cycle once their guard is hit
        sources = [s for s in self.sources if not getattr(s, "quota_exhausted", lambda: False)()]
        if not sources:
            log.info("refresh skipped: no source has quota left")
            return 0
        today = datetime.fromtimestamp(self.clock()).date()  # local date, same as app.py
        conn = connect(self.db_path)
        try:
            rows = conn.execute("""SELECT DISTINCT origin, dest, cabin, date_from, date_to
                                   FROM saved_searches WHERE active=1""").fetchall()
            found = []
            for r in rows:
                try:
                    d0 = max(date.fromisoformat(r["date_from"]) if r["date_from"] else today, today)
                    d1 = date.fromisoformat(r["date_to"]) if r["date_to"] else d0 + timedelta(days=13)
                    if d1 < d0:
                        continue  # search window is entirely in the past
                    q = SearchQuery(r["origin"], r["dest"], d0, d1, r["cabin"])
                    found += search_all(conn, sources, q, now=self.clock, **self.opts)[0]
                except Exception:
                    log.exception("refresh failed for %s-%s", r["origin"], r["dest"])
            # once per cycle: overlapping date ranges must not email a route search twice
            return check_alerts(conn, found, self.mailer, self.base_url, self.clock)
        finally:
            conn.close()

    def start(self):
        def loop():
            while not self._stop.wait(self.interval):
                try:
                    self.run_once()
                except Exception:
                    log.exception("refresh cycle failed")
        threading.Thread(target=loop, daemon=True, name="refresher").start()

    def stop(self):
        self._stop.set()
