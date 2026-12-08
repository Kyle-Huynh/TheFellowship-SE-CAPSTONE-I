"""python -m flightagg [--port N] [--refresh-minutes N] [--db PATH]
python -m flightagg search ORIGIN DEST YYYY-MM-DD [--cabin economy] [--passengers N] [--db PATH]
python -m flightagg refresh [--db PATH]"""
import argparse
import logging
import os
import sys
from datetime import date, datetime, timezone

from .app import create_app
from .refresher import Refresher

REAL_REFRESH_MINUTES = 720  # real (quota-limited) sources: keep background polling rare


def serve(argv):
    ap = argparse.ArgumentParser(prog="flightagg")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--refresh-minutes", type=float, default=None,
                    help=f"default 15 for demo only, {REAL_REFRESH_MINUTES} when a real source is enabled; 0 disables")
    ap.add_argument("--db", default="flights.db")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)

    app = create_app(a.db)
    ext = app.extensions["flightagg"]
    base = os.environ.get("BASE_URL") or f"http://{a.host}:{a.port}"
    minutes = a.refresh_minutes
    if minutes is None:
        minutes = REAL_REFRESH_MINUTES if any(s.name != "demo" for s in ext["sources"]) else 15
    if minutes > 0:
        Refresher(a.db, ext["sources"], ext["mailer"], base, minutes).start()
    app.run(host=a.host, port=a.port, threaded=True)


def _fmt(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M")


def search(argv, out=None, env=None):
    """One collector search against the enabled sources; prints a table + source status."""
    out = out or sys.stdout
    from . import airports
    from .collector import search_all
    from .db import connect, init_db
    from .models import CABINS, SearchQuery
    from .sources import enabled_sources

    ap = argparse.ArgumentParser(prog="flightagg search")
    ap.add_argument("origin")
    ap.add_argument("dest")
    ap.add_argument("date", type=date.fromisoformat, metavar="YYYY-MM-DD")
    ap.add_argument("--cabin", default="economy", choices=CABINS)
    ap.add_argument("--passengers", type=int, default=1)
    ap.add_argument("--db", default="flights.db")
    a = ap.parse_args(argv)
    env = os.environ if env is None else env
    try:
        origin, dest = airports.require(a.origin, "origin"), airports.require(a.dest, "destination")
    except airports.AirportError as e:
        print(f"error: {e}", file=out)
        return 2
    q = SearchQuery(origin, dest, a.date, a.date, a.cabin, max(1, a.passengers))

    init_db(a.db)
    sources = enabled_sources(env, a.db)
    if not sources:
        print("no sources enabled (set SERPAPI_KEY or FLIGHTAGG_SOURCES=demo)", file=out)
        return 1
    conn = connect(a.db)
    try:
        flights, status = search_all(conn, sources, q)
    finally:
        conn.close()

    cols = ("airline", "flight", "depart", "arrive", "stops", "price", "source")
    rows = [(f["airline"], f["flight_num"], _fmt(f["d_ts"]), _fmt(f["a_ts"]), str(f["stops"]),
             f"${f['price_cents'] / 100:,.2f}", f["website"]) for f in sorted(flights, key=lambda f: f["price_cents"])]
    widths = [max(len(r[i]) for r in [cols, *rows]) for i in range(len(cols))]
    for r in [cols, *rows]:
        print("  ".join(v.ljust(w) for v, w in zip(r, widths)).rstrip(), file=out)
    if not rows:
        print("(no flights)", file=out)
    print("sources:", file=out)
    for s in status:
        print(f"  {s['name']}: {'ok' if s['ok'] else 'ERROR ' + str(s['error'])} "
              f"({s['count']} flights, {s['dropped']} dropped)", file=out)
    return 0 if any(s["ok"] for s in status) else 1


def refresh(argv):
    """One background check of the tracked searches, then exit (for a scheduler while the web app is closed)."""
    from .db import init_db
    from .mailer import Mailer
    from .sources import enabled_sources

    ap = argparse.ArgumentParser(prog="flightagg refresh")
    ap.add_argument("--db", default="flights.db")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    if not os.path.exists(a.db):  # a task started in the wrong folder must not quietly make an empty database
        print(f"error: no database at {os.path.abspath(a.db)} (start this in the folder the app runs in)")
        return 1
    init_db(a.db)
    sources = enabled_sources(os.environ, a.db)
    if not sources:
        print("no sources enabled (set SERPAPI_KEY or FLIGHTAGG_SOURCES=demo)")
        return 1
    base = os.environ.get("BASE_URL") or "http://127.0.0.1:5000"
    sent = Refresher(a.db, sources, Mailer(), base).run_once()
    print(f"refresh done: {sent} alert(s) sent")
    return 0


def load_dotenv(path=".env"):
    """Tiny KEY=value loader so you don't have to export vars every session. Real env vars win."""
    try:
        lines = open(path, encoding="utf8").read().splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    load_dotenv()
    if argv and argv[0] == "search":
        return search(argv[1:])
    if argv and argv[0] == "refresh":
        return refresh(argv[1:])
    serve(argv)


if __name__ == "__main__":
    sys.exit(main())
