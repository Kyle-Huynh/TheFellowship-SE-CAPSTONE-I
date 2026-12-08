"""Price-drop alerts for saved searches."""
import logging
import time
from datetime import datetime, timezone

from .airlines import same_airline
from .query import site_url

log = logging.getLogger(__name__)


def _matches(s, f):
    if s["flight_id"] is not None:  # tracks one flight: only the price matters
        return s["flight_id"] == f["flight_id"] and f["price_cents"] <= s["max_price_cents"]
    day = datetime.fromtimestamp(f["d_ts"], timezone.utc).date().isoformat()
    return (s["origin"] == f["origin"] and s["dest"] == f["dest"]
            and (not s["date_from"] or day >= s["date_from"])
            and (not s["date_to"] or day <= s["date_to"])
            and (not s["airline"] or same_airline(s["airline"], f["airline"]))
            and (s["max_stops"] is None or f["stops"] <= s["max_stops"])
            and (not s["cabin"] or s["cabin"] == f["cabin"])
            and f["price_cents"] <= s["max_price_cents"])


def _follow_retimed(conn, flights, hidden):
    """A changed departure time is stored as a new flight row: move single-flight tracking and its alerts there."""
    listed = {f["flight_id"] for f in flights}
    # hidden rows (removed by an admin) are never followed from or onto
    tracked = conn.execute("""SELECT s.search_id, fl.* FROM saved_searches s JOIN flights fl USING(flight_id)
                              WHERE fl.hidden=0 AND fl.flight_num<>''""").fetchall()
    for old in tracked:
        if old["flight_id"] in listed:  # still listed: stay, even if the same number also flies at another time
            continue
        same = [f for f in flights
                if all(f[k] == old[k] for k in ("flight_num", "origin", "dest", "cabin"))
                and f["d_ts"] // 86400 == old["d_ts"] // 86400 and f["flight_id"] not in hidden]
        if not same:
            continue
        new = min(same, key=lambda f: abs(f["d_ts"] - old["d_ts"]))["flight_id"]
        conn.execute("UPDATE saved_searches SET flight_id=? WHERE search_id=?", (new, old["search_id"]))
        conn.execute("UPDATE alerts SET flight_id=? WHERE search_id=? AND flight_id=?",
                     (new, old["search_id"], old["flight_id"]))


def _forget_risen(conn, flights):
    """A flight seen back above a search's target ends that alert, so the next drop emails again. Only flights
    in this result set count, and their latest stored price decides: this set may be older than the alert."""
    conn.executemany("""DELETE FROM alerts WHERE flight_id=? AND search_id IN (
                            SELECT search_id FROM saved_searches WHERE max_price_cents <
                                (SELECT price_cents FROM price_records WHERE flight_id=?
                                 ORDER BY ts DESC, rec_id DESC LIMIT 1))""",
                     [(f["flight_id"], f["flight_id"]) for f in flights])


def check_alerts(conn, flights, mailer, base_url, now=time.time, one_traveler=True):
    """Email once per price drop: skipped if this search already alerted at the same or a lower
    price, until that flight goes back above the target. A route search only gets its cheapest
    matching flight. Returns the number of alerts sent.

    Only 1-traveler results (what the background check uses) may move tracking or forget alerts: fares each
    for more travelers can differ, which would look like a rise and re-send the same email."""
    flights = list({f["flight_id"]: f for f in flights}.values())  # overlapping refresh ranges: last seen wins
    # read now, not at collection time: an admin may have hidden a listing before this (background) check runs
    hidden = {r[0] for r in conn.execute("SELECT flight_id FROM flights WHERE hidden=1")}
    if one_traveler:
        _follow_retimed(conn, flights, hidden)  # before forgetting and matching: both go by the tracked flight_id
        _forget_risen(conn, flights)
        conn.commit()  # no write lock while emails are being sent
    searches = conn.execute("""SELECT s.*, u.email FROM saved_searches s
                               JOIN users u ON u.user_id=s.user_id WHERE s.active=1""").fetchall()
    sent = 0
    t = int(now())
    for s in searches:
        # departed flights never alert; the duplicate check below uses the same cutoff, or they would repeat
        matching = [f for f in flights if f["flight_id"] not in hidden and f["d_ts"] > t and _matches(s, f)]
        if s["flight_id"] is None and matching:
            matching = [min(matching, key=lambda f: f["price_cents"])]
        for f in matching:
            # only earlier alerts about flights still bookable count: a departed or removed one must not
            # keep the search quiet forever
            if conn.execute("""SELECT 1 FROM alerts a JOIN flights fl ON fl.flight_id=a.flight_id
                               WHERE a.search_id=? AND a.price_cents<=? AND fl.hidden=0 AND fl.d_ts>?""",
                            (s["search_id"], f["price_cents"], t)).fetchone():
                continue
            price = f["price_cents"] / 100
            day = datetime.fromtimestamp(f["d_ts"], timezone.utc).strftime("%Y-%m-%d %H:%M")
            body = (f"Good news: {f['airline']} flight {f['flight_num']} from {f['origin']} to {f['dest']} "
                    f"on {day} is now ${price:.2f} USD per traveler "
                    f"(your limit: ${s['max_price_cents'] / 100:.2f} per traveler).\n\n"
                    f"Book with the airline: {site_url(f, s['passengers'])}\n\n"
                    f"Stop these alerts: {base_url}/api/alerts/unsubscribe/{s['unsub_token']}\n")
            try:
                subject = f"Price drop: {f['origin']} to {f['dest']} now ${price:.2f} per traveler"
                mailer.send(s["email"], subject, body)
            except Exception:
                log.exception("alert email to %s failed; will retry on next check", s["email"])
                continue
            conn.execute("INSERT INTO alerts(search_id, flight_id, price_cents, ts) VALUES(?,?,?,?)",
                         (s["search_id"], f["flight_id"], f["price_cents"], int(now())))
            conn.commit()
            sent += 1
    return sent
