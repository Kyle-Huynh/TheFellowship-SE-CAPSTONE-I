"""Flask app factory and JSON API."""
import html
import os
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import wraps
from urllib.parse import parse_qsl

from flask import Flask, Response, g, jsonify, redirect, request, send_from_directory, session
from werkzeug.exceptions import HTTPException

from . import airlines, airports, auth, collector, fx
from .alerts import check_alerts
from .db import connect, init_db
from .mailer import Mailer
from .models import CABINS
from .query import BadRequest, apply_filters, flight_json, iso, parse_search, site_url, sort_flights
from .sources import SourceError, enabled_sources

EDITABLE = {"airline": str, "stops": int, "carry_on": str,
            "cancellation": str, "pets": str, "url": str, "hidden": int}
NOT_NULL = {"airline", "stops", "url", "hidden"}  # NOT NULL columns in the schema


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def _post_page(provider, url, post_data):
    """Tiny self-submitting form that replays a provider's POST booking request. Everything is escaped."""
    esc = lambda v: html.escape(str(v), quote=True)  # noqa: E731
    fields = "".join(f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">'
                     for k, v in parse_qsl(post_data or "", keep_blank_values=True))
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="referrer" content="no-referrer">'
            f"<title>Opening {esc(provider)}</title></head>"
            f'<body onload="document.forms[0].submit()"><p>Opening {esc(provider)}&hellip;</p>'
            f'<form method="post" action="{esc(url)}">{fields}'
            f'<noscript><button type="submit">Continue to {esc(provider)}</button></noscript></form></body></html>')


def create_app(db_path="flights.db", sources=None, mailer=None, testing=False, env=None,
               clock=time.time, collector_opts=None, secret_key=None, result_cache=None, async_alerts=None):
    """result_cache: collector.ResultCache (default 90 s, FLIGHTAGG_RESULT_CACHE_SECONDS; off when testing).
    async_alerts: run alert checks on a background thread after the response (default: unless testing)."""
    env = os.environ if env is None else env
    app = Flask(__name__)
    app.config.update(TESTING=testing, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                      SECRET_KEY=secret_key or env.get("SECRET_KEY") or secrets.token_hex(32))
    sources = enabled_sources(env, db_path) if sources is None else sources
    mailer = mailer or Mailer(env)
    opts = {"now": clock, **(collector_opts or {})}
    if result_cache is None:
        try:
            ttl = float(env.get("FLIGHTAGG_RESULT_CACHE_SECONDS", 0 if testing else 90))
        except ValueError:
            ttl = 90.0
        result_cache = collector.ResultCache(ttl)
    async_alerts = (not testing) if async_alerts is None else async_alerts
    alert_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="alerts") if async_alerts else None
    app.extensions["flightagg"] = {"sources": sources, "mailer": mailer, "db_path": db_path,
                                   "result_cache": result_cache, "alert_pool": alert_pool}

    init_db(db_path)
    if env.get("ADMIN_EMAIL") and env.get("ADMIN_PASSWORD"):
        conn = connect(db_path)
        try:
            auth.seed_admin(conn, env["ADMIN_EMAIL"], env["ADMIN_PASSWORD"], clock())
        finally:
            conn.close()

    def db():
        if "db" not in g:
            g.db = connect(db_path)
        return g.db

    def base_url():
        return (env.get("BASE_URL") or request.host_url).rstrip("/")

    def today():
        return datetime.fromtimestamp(clock(), timezone.utc).date()

    def body():
        data = request.get_json(silent=True)
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ApiError(400, "JSON object expected")
        return data

    def login_required(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if g.user is None:
                raise ApiError(401, "login required")
            return fn(*a, **kw)
        return wrapper

    def admin_required(fn):
        @login_required
        @wraps(fn)
        def wrapper(*a, **kw):
            if g.user["role"] != "admin":
                raise ApiError(403, "admin only")
            return fn(*a, **kw)
        return wrapper

    @app.teardown_appcontext
    def close_db(_):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    @app.before_request
    def load_user():
        # JSON-only writes + SameSite=Lax cookies are the CSRF defence.
        if request.method in ("POST", "PUT", "PATCH") and request.path.startswith("/api/") and not request.is_json:
            raise ApiError(415, "Content-Type must be application/json")
        g.user = None
        if "uid" in session:
            g.user = db().execute("SELECT * FROM users WHERE user_id=?", (session["uid"],)).fetchone()

    @app.errorhandler(ApiError)
    def on_api_error(e):
        return jsonify(error=e.message), e.status

    @app.errorhandler(auth.AuthError)
    def on_auth_error(e):
        return jsonify(error=str(e)), e.status

    @app.errorhandler(BadRequest)
    def on_bad_request(e):
        return jsonify(error=str(e)), 400

    @app.errorhandler(HTTPException)
    def on_http_error(e):
        return jsonify(error=e.description), e.code

    # ---- static / health -------------------------------------------------
    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    @app.get("/api/health")
    def health():
        return jsonify(ok=True, sources=[s.name for s in sources])

    # ---- auth ------------------------------------------------------------
    @app.post("/api/register")
    def register():
        d = body()
        user = auth.register(db(), d.get("email"), d.get("password"), d.get("name"), d.get("phone"), clock())
        session["uid"] = user["user_id"]
        return jsonify(user=auth.public(user)), 201

    # TODO: no rate limiting on login / password reset yet; add it (flask-limiter) before real users.
    # Also set SESSION_COOKIE_SECURE once this is served over https.
    @app.post("/api/login")
    def login():
        d = body()
        user = auth.authenticate(db(), d.get("email"), d.get("password"))
        if not user:
            raise ApiError(401, "invalid email or password")
        session.clear()
        session["uid"] = user["user_id"]
        return jsonify(user=auth.public(user))

    @app.post("/api/logout")
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.get("/api/me")
    def me():
        return jsonify(user=auth.public(g.user) if g.user else None)

    @app.post("/api/password-reset/request")
    def reset_request():
        found = auth.create_reset(db(), body().get("email"), clock())
        if found:  # same response either way so emails cannot be enumerated
            user, token = found
            try:
                mailer.send(user["email"], "Reset your Flight Aggregator password",
                            f"Use this link within 1 hour to choose a new password:\n"
                            f"{base_url()}/#reset={token}\n\nIf you did not ask for this, ignore this email.\n")
            except Exception:
                app.logger.exception("password reset email failed")
        return jsonify(ok=True)

    @app.post("/api/password-reset/confirm")
    def reset_confirm():
        d = body()
        auth.confirm_reset(db(), d.get("token"), d.get("password"), clock())
        return jsonify(ok=True)

    # ---- search ----------------------------------------------------------
    def dispatch_alerts(flights):
        """Alert emails can be slow (SMTP): off the request path, one worker, own connection."""
        burl = base_url()
        if alert_pool is None:
            check_alerts(db(), flights, mailer, burl, clock)
            return

        def job():
            conn = connect(db_path)
            try:
                check_alerts(conn, flights, mailer, burl, clock)
            except Exception:
                app.logger.exception("background alert check failed")
            finally:
                conn.close()
        alert_pool.submit(job)

    @app.get("/api/search")
    @login_required
    def search():
        t0 = time.perf_counter()
        p = parse_search(request.args, today())
        t_parse = time.perf_counter()
        legs = [p.q] + ([p.return_q] if p.return_q else [])
        timing = {}
        results = collector.search_many(db(), sources, legs, cache=result_cache, timing=timing, **opts)
        t_collect = time.perf_counter()
        if timing["cache_hits"] < len(legs):  # fresh data: check alerts (cached results were checked already)
            dispatch_alerts([f for fl, _ in results for f in fl])
        t_alerts = time.perf_counter()
        (out, status), back = results[0], []
        if p.return_q:
            back, status2 = results[1]
            by_name = {s["name"]: s for s in status}
            for s in status2:
                m = by_name[s["name"]]
                m.update(ok=m["ok"] and s["ok"], error=m["error"] or s["error"],
                         count=m["count"] + s["count"], dropped=m["dropped"] + s["dropped"])

        def shape(fl):
            fl = sort_flights(apply_filters(fl, p), p.sort, p.desc)
            return [flight_json(f, p.currency, p.q.passengers) for f in fl]
        flights = shape(out)
        resp = {"flights": flights, "sourceStatus": status, "fx_disclaimer": fx.DISCLAIMER,
                "count": len(flights), "currency": p.currency,
                "origin_airport": airports.get(p.q.origin), "dest_airport": airports.get(p.q.dest)}
        if p.return_q:
            resp["return_flights"] = shape(back)
        t_shape = time.perf_counter()
        ms = lambda a, b: round((b - a) * 1000, 1)  # noqa: E731
        resp["timing_ms"] = {"parse": ms(t0, t_parse), "fetch": round(timing.get("fetch_ms", 0), 1),
                             "clean": round(timing.get("clean_ms", 0), 1), "save": round(timing.get("save_ms", 0), 1),
                             "alerts": ms(t_collect, t_alerts), "shape": ms(t_alerts, t_shape),
                             "cached": timing["cache_hits"] == len(legs)}
        t_json = time.perf_counter()
        r = jsonify(resp)
        t_end = time.perf_counter()
        tm = resp["timing_ms"]
        r.headers["Server-Timing"] = ", ".join(
            f"{k};dur={tm[k]}" for k in ("parse", "fetch", "clean", "save", "alerts", "shape")
        ) + f", json;dur={ms(t_json, t_end)}, total;dur={ms(t0, t_end)}"
        return r

    @app.get("/api/airports")
    def airport_lookup():
        try:
            limit = max(1, min(int(request.args.get("limit", 8)), airports.MAX_LIMIT))
        except ValueError:
            limit = 8
        return jsonify(airports.search_full(request.args.get("q", "")[:airports.MAX_QUERY], limit))

    # ---- booking (exact provider offers; one metered SerpAPI call, cached) ----
    def visible_flight(fid):
        row = db().execute("SELECT * FROM flights WHERE flight_id=? AND hidden=0", (fid,)).fetchone()
        if not row:
            raise ApiError(404, "flight not found")
        return row

    def booking_for(f, passengers):
        """(options, reason): serpapi offers, or ([], why not) when the airline link must be used."""
        src = next((s for s in sources if hasattr(s, "booking_options")), None)
        if not f["booking_token"] or src is None:
            return [], "no exact booking offers for this flight"
        day = datetime.fromtimestamp(f["d_ts"], timezone.utc).date().isoformat()
        try:
            opts = src.booking_options(origin=f["origin"], dest=f["dest"], day=day, cabin=f["cabin"],
                                       passengers=passengers, token=f["booking_token"])
        except SourceError as e:
            return [], str(e) or "booking lookup failed"
        except Exception:
            app.logger.exception("booking lookup failed")
            return [], "booking lookup failed"
        opts = [o for o in opts if o.get("url")]
        return opts, None if opts else "no booking offers returned"

    def passengers_arg():
        try:
            return max(1, min(int(request.args.get("passengers", 1)), 9))
        except ValueError:
            raise BadRequest("passengers must be an integer")

    def airline_fallback(f, passengers, reason):
        url = site_url(dict(f), passengers)
        provider = (airlines.get(airlines.resolve_iata(f["flight_num"], f["airline"])) or {}).get("name") or f["airline"]
        opt = {"provider": provider, "price": None, "url": url, "method": "GET", "post_data": None} if url else None
        return {"flight_id": f["flight_id"], "available": False, "source": "airline", "reason": reason,
                "options": [opt] if opt else []}

    @app.get("/api/flights/<int:fid>/booking")
    @login_required
    def booking(fid):
        f, n = visible_flight(fid), passengers_arg()
        opts, reason = booking_for(f, n)
        if not opts:
            return jsonify(airline_fallback(f, n, reason))
        out = []
        for i, o in enumerate(opts):
            post = o["method"] == "POST"
            out.append({"provider": o["provider"], "price": o["price"], "method": o["method"],
                        "post_data": o["post_data"] if post else None,
                        "url": f"/api/flights/{fid}/booking/go?option={i}&passengers={n}" if post else o["url"]})
        return jsonify(flight_id=fid, available=True, source="serpapi", reason=None, options=out)

    @app.get("/api/flights/<int:fid>/booking/go")
    @login_required
    def booking_go(fid):
        f, n = visible_flight(fid), passengers_arg()
        try:
            idx = int(request.args.get("option", ""))
        except ValueError:
            raise BadRequest("option must be an integer")
        opts, reason = booking_for(f, n)
        if not opts:  # quota hit / expired offer: land on the airline instead of an error page
            fallback = airline_fallback(f, n, reason)["options"]
            if not fallback:
                raise ApiError(404, "no booking link available")
            return redirect(fallback[0]["url"], 302)
        if not 0 <= idx < len(opts):
            raise ApiError(404, "booking option not found")
        o = opts[idx]
        if o["method"] != "POST":
            return redirect(o["url"], 302)
        resp = Response(_post_page(o["provider"], o["url"], o["post_data"]), mimetype="text/html")
        resp.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                             "X-Content-Type-Options": "nosniff"})
        return resp

    @app.get("/api/flights/<int:fid>/history")
    @login_required
    def history(fid):
        try:
            days = max(1, min(int(request.args.get("days", 7)), 90))
        except ValueError:
            raise BadRequest("days must be an integer")
        if not db().execute("SELECT 1 FROM flights WHERE flight_id=? AND hidden=0", (fid,)).fetchone():
            raise ApiError(404, "flight not found")
        rows = db().execute("SELECT * FROM price_records WHERE flight_id=? AND ts>=? ORDER BY ts",
                            (fid, clock() - days * 86400)).fetchall()
        points = [{"rec_id": r["rec_id"], "ts": r["ts"], "price": r["price_cents"] / 100,
                   "currency": r["currency"], "website": r["website"]} for r in rows]
        daily = {}
        for pt in points:
            day = datetime.fromtimestamp(pt["ts"], timezone.utc).strftime("%Y-%m-%d")
            daily[day] = min(daily.get(day, pt["price"]), pt["price"])
        return jsonify(flight_id=fid, points=points, daily=[{"date": d, "price": v} for d, v in sorted(daily.items())])

    # ---- saved searches / alerts ----------------------------------------
    def search_json(r):
        f = db().execute("SELECT airline, flight_num, d_ts FROM flights WHERE flight_id=?",
                         (r["flight_id"],)).fetchone()
        return {"search_id": r["search_id"], "origin": r["origin"], "dest": r["dest"],
                "flight_id": r["flight_id"],
                "flight": {"airline": f["airline"], "flight_num": f["flight_num"],
                           "departure": iso(f["d_ts"])} if f else None,
                "origin_airport": airports.get(r["origin"]), "dest_airport": airports.get(r["dest"]),
                "date_from": r["date_from"], "date_to": r["date_to"],
                "max_price": r["max_price_cents"] / 100, "airline": r["airline"],
                "max_stops": r["max_stops"], "cabin": r["cabin"], "passengers": r["passengers"],
                "trip_type": r["trip_type"], "active": bool(r["active"])}

    @app.post("/api/saved-searches")
    @login_required
    def saved_create():
        d = body()
        fid = d.get("flight_id")
        if fid is not None:  # track one flight: route, date and cabin come from the stored listing
            if not isinstance(fid, int) or isinstance(fid, bool):
                raise ApiError(400, "flight_id must be an integer")
            if not 0 < fid < 2 ** 63:  # outside SQLite's integer range
                raise ApiError(404, "flight not found")
            f = visible_flight(fid)
            day = datetime.fromtimestamp(f["d_ts"], timezone.utc).date().isoformat()
            d = {"max_price": d.get("max_price"), "passengers": d.get("passengers"), "trip_type": d.get("trip_type"),
                 "origin": f["origin"], "dest": f["dest"], "date_from": day, "date_to": day, "cabin": f["cabin"]}
            origin, dest = f["origin"], f["dest"]
        else:
            try:
                origin = airports.require(d.get("origin"), "origin")
                dest = airports.require(d.get("dest"), "destination")
            except airports.AirportError as e:
                raise ApiError(400, str(e))
            if origin == dest:
                raise ApiError(400, "origin and dest must differ")
        try:
            max_price = float(d.get("max_price"))
            if not 0 < max_price < 1e7:
                raise ValueError
        except (TypeError, ValueError):
            raise ApiError(400, "max_price (USD, > 0) is required")
        dates = {}
        for k in ("date_from", "date_to"):
            if d.get(k):
                try:
                    dates[k] = datetime.strptime(d[k], "%Y-%m-%d").date().isoformat()  # zero-padded: compared as text
                except (TypeError, ValueError):
                    raise ApiError(400, f"{k} must be YYYY-MM-DD")
        if len(dates) == 2 and dates["date_from"] > dates["date_to"]:
            raise ApiError(400, "date_from must not be later than date_to")
        cabin = str(d.get("cabin") or "economy").lower()
        max_stops = d.get("max_stops")
        try:
            passengers = max(1, min(int(d.get("passengers") or 1), 9))
        except (TypeError, ValueError):
            raise ApiError(400, "passengers must be an integer")
        if cabin not in CABINS or (max_stops is not None and (not isinstance(max_stops, int) or not 0 <= max_stops <= 5)):
            raise ApiError(400, "invalid cabin or max_stops")
        cur = db().execute(
            """INSERT INTO saved_searches(user_id, origin, dest, date_from, date_to, max_price_cents, airline,
                                          max_stops, cabin, passengers, trip_type, unsub_token, created_ts, flight_id)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (g.user["user_id"], origin, dest, dates.get("date_from"), dates.get("date_to"),
             round(max_price * 100), d.get("airline") or None, max_stops, cabin,
             passengers,
             "round" if d.get("trip_type") == "round" else "oneway", secrets.token_urlsafe(24), int(clock()), fid))
        db().commit()
        row = db().execute("SELECT * FROM saved_searches WHERE search_id=?", (cur.lastrowid,)).fetchone()
        return jsonify(search=search_json(row)), 201

    def own_search(sid):
        row = db().execute("SELECT * FROM saved_searches WHERE search_id=? AND user_id=?",
                           (sid, g.user["user_id"])).fetchone()
        if not row:
            raise ApiError(404, "saved search not found")
        return row

    @app.get("/api/saved-searches")
    @login_required
    def saved_list():
        rows = db().execute("SELECT * FROM saved_searches WHERE user_id=? ORDER BY search_id",
                            (g.user["user_id"],)).fetchall()
        return jsonify(searches=[search_json(r) for r in rows])

    @app.patch("/api/saved-searches/<int:sid>")
    @login_required
    def saved_toggle(sid):
        row = own_search(sid)
        active = body().get("active")
        active = (not row["active"]) if active is None else bool(active)
        db().execute("UPDATE saved_searches SET active=? WHERE search_id=?", (int(active), sid))
        db().commit()
        return jsonify(search=search_json(own_search(sid)))

    @app.delete("/api/saved-searches/<int:sid>")
    @login_required
    def saved_delete(sid):
        own_search(sid)
        db().execute("DELETE FROM saved_searches WHERE search_id=?", (sid,))
        db().commit()
        return jsonify(ok=True)

    @app.get("/api/alerts/unsubscribe/<token>")
    def unsubscribe(token):
        cur = db().execute("UPDATE saved_searches SET active=0 WHERE unsub_token=?", (token,))
        db().commit()
        if not cur.rowcount:
            return Response("<p>This unsubscribe link is not valid.</p>", 404, mimetype="text/html")
        return Response("<p>You have been unsubscribed from this price alert.</p>", mimetype="text/html")

    # ---- reports ---------------------------------------------------------
    @app.post("/api/reports")
    @login_required
    def report_create():
        d = body()
        try:
            fid = int(d.get("flight_id"))
        except (TypeError, ValueError):
            raise ApiError(400, "flight_id is required")
        if not db().execute("SELECT 1 FROM flights WHERE flight_id=?", (fid,)).fetchone():
            raise ApiError(404, "flight not found")
        dup = db().execute("SELECT report_id FROM reports WHERE flight_id=? AND user_id=? AND status='open'",
                           (fid, g.user["user_id"])).fetchone()
        if dup:
            return jsonify(report_id=dup["report_id"], duplicate=True)
        cur = db().execute("INSERT INTO reports(flight_id, user_id, reason, ts) VALUES(?,?,?,?)",
                           (fid, g.user["user_id"], str(d.get("reason") or "")[:500], int(clock())))
        db().commit()
        return jsonify(report_id=cur.lastrowid), 201

    # ---- admin -----------------------------------------------------------
    @app.get("/api/admin/flights")
    @admin_required
    def admin_flights():
        rows = db().execute("""SELECT f.*, (SELECT price_cents FROM price_records p WHERE p.flight_id=f.flight_id
                                            ORDER BY ts DESC, rec_id DESC LIMIT 1) AS latest_price_cents,
                                      (SELECT COUNT(*) FROM price_records p WHERE p.flight_id=f.flight_id) AS records
                               FROM flights f ORDER BY f.flight_id DESC LIMIT 500""").fetchall()
        return jsonify(flights=[{k: v for k, v in dict(r).items() if k != "booking_token"} for r in rows])

    @app.delete("/api/admin/price-records/<int:rid>")
    @admin_required
    def admin_delete_record(rid):
        cur = db().execute("DELETE FROM price_records WHERE rec_id=?", (rid,))
        db().commit()
        if not cur.rowcount:
            raise ApiError(404, "price record not found")
        return jsonify(ok=True)

    def get_flight(fid):
        row = db().execute("SELECT * FROM flights WHERE flight_id=?", (fid,)).fetchone()
        if not row:
            raise ApiError(404, "flight not found")
        return row

    @app.patch("/api/admin/flights/<int:fid>")
    @admin_required
    def admin_edit_flight(fid):
        get_flight(fid)
        d = body()
        updates = {}
        for k, v in d.items():
            if k not in EDITABLE:
                raise ApiError(400, f"field not editable: {k}")
            if v is None:
                if k in NOT_NULL:
                    raise ApiError(400, f"{k} is required")
            elif not isinstance(v, EDITABLE[k]) or isinstance(v, bool):
                raise ApiError(400, f"invalid value for {k}")
            elif k == "airline" and not v.strip():  # a blank url is fine: "no link"
                raise ApiError(400, f"{k} is required")
            updates[k] = v
        if updates.get("hidden", 0) not in (0, 1) or not 0 <= updates.get("stops", 0) <= 5:
            raise ApiError(400, "invalid hidden or stops")
        if updates:
            sets = ", ".join(f"{k}=?" for k in updates)
            db().execute(f"UPDATE flights SET {sets} WHERE flight_id=?", (*updates.values(), fid))
            db().commit()
            result_cache.clear()
        return jsonify(flight={k: v for k, v in dict(get_flight(fid)).items() if k != "booking_token"})

    @app.delete("/api/admin/flights/<int:fid>")
    @admin_required
    def admin_hide_flight(fid):
        get_flight(fid)
        db().execute("UPDATE flights SET hidden=1 WHERE flight_id=?", (fid,))
        db().commit()
        result_cache.clear()
        return jsonify(ok=True)

    @app.get("/api/admin/reports")
    @admin_required
    def admin_reports():
        status = request.args.get("status")
        rows = db().execute("""SELECT r.*, u.email AS reporter, f.flight_num, f.airline, f.origin, f.dest,
                                      f.d_ts, f.hidden
                               FROM reports r JOIN flights f USING(flight_id) JOIN users u USING(user_id)
                               WHERE (? IS NULL OR r.status=?) ORDER BY r.report_id DESC""",
                           (status, status)).fetchall()
        return jsonify(reports=[dict(r) for r in rows])

    @app.post("/api/admin/reports/<int:rid>")
    @admin_required
    def admin_report_action(rid):
        row = db().execute("SELECT * FROM reports WHERE report_id=?", (rid,)).fetchone()
        if not row:
            raise ApiError(404, "report not found")
        action = body().get("action")
        if action == "dismiss":
            db().execute("UPDATE reports SET status='dismissed' WHERE report_id=?", (rid,))
        elif action == "remove":
            db().execute("UPDATE flights SET hidden=1 WHERE flight_id=?", (row["flight_id"],))
            db().execute("UPDATE reports SET status='removed' WHERE flight_id=? AND status='open'",
                         (row["flight_id"],))
            db().execute("UPDATE reports SET status='removed' WHERE report_id=?", (rid,))
        else:
            raise ApiError(400, "action must be dismiss or remove")
        db().commit()
        result_cache.clear()
        return jsonify(ok=True)

    return app
