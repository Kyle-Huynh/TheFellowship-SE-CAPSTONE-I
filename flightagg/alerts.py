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


def check_alerts(conn, flights, mailer, base_url, now=time.time):
    """Email once per price drop: skipped if this search already alerted at the same or a lower
    price. A route search only gets its cheapest matching flight. Returns the number of alerts sent."""
    searches = conn.execute("""SELECT s.*, u.email FROM saved_searches s
                               JOIN users u ON u.user_id=s.user_id WHERE s.active=1""").fetchall()
    # read now, not at collection time: an admin may have hidden a listing before this (background) check runs
    hidden = {r[0] for r in conn.execute("SELECT flight_id FROM flights WHERE hidden=1")}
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
