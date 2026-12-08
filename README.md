# Fellowship Flights (Flight Aggregator)

CS 4090 SE Capstone I - The Fellowship. Searches one-way and round-trip flights from several
airlines in one place, keeps price history, emails users when a fare reaches their target price,
takes reports of bad listings, and gives admins tools to manage data. Live fares come from one
source, SerpAPI (Google Flights results); without a key an offline demo source makes up flights.

Stack: Python 3.10+, Flask, SQLite, vanilla JS frontend.

## What it does

- **Accounts:** register, sign in and out, reset a password by email. You must be signed in to search.
  For one email from one address, 5 failed sign-ins in 15 minutes or 3 reset requests in an hour block
  further tries for a while (counted in memory, so a restart clears them).
- **Search:** one way or round trip (a round trip is two one-way searches, priced per direction), cabin,
  travelers, flexible dates (+/- 3 days), currency. Show Best, Cheapest or Fastest first; filter by
  price, stops, departure time and airline.
- **Flight info:** times, stops, price, policies when the source has them, and a 7-day price history.
- **Booking** happens on the airline's or travel seller's own site; the app only links there.
- **Track price** on a flight watches that one flight, or any flight on the route that day (same cabin,
  no more stops than that one). **Track a route** on the Saved searches page needs no search first and
  has optional dates, airline, max stops and cabin. You set a target price per traveler in USD; searches can be
  paused, deleted, or turned off with the link in the alert email. A route search sends one email per
  check, about the cheapest matching flight, and another only when the price drops below that. An alert
  watches one direction only. A latest date in the past or an unknown airline name is refused.
- **Report** a listing that looks wrong.
- **Admin:** dismiss a report or remove the listing, delete bad price records, hide or unhide flights,
  and **Edit** a listing: airline, stops, carry-on, cancellation, pets, provider link, hidden.
  Flight number, cabin, route and times cannot be edited. Edited fields are kept when prices refresh.

Alerts are checked after a new search and by a background refresher while the server is running
(every 15 minutes on demo data, every 720 minutes with SerpAPI; `--refresh-minutes`, 0 turns it off).
With SerpAPI, a tracked route with a date range is only auto-checked on its earliest date.

## Run

```
pip install -r requirements.txt
python -m flightagg --port 5000                      # web app + background price refresher
python -m flightagg search JFK LHR 2026-12-20        # one CLI search (use a future date), prints results + source status
pip install pytest                                   # only needed for the tests
python -m pytest tests -q                            # 37 tests, no network
```

Then open http://localhost:5000. Data is kept in `flights.db`; `--db PATH` picks another file.

The 37 tests in `tests/test_cases.py` are the test cases in section 6 of the project document, one test
per row. They use demo flights, a temporary database and a fake mailer, so no keys are needed.

With no API key set, only the offline `demo` source is used: made-up airlines, the same schedule for the
same route and date, prices that drift by the hour, and booking links that do not open.

## Configuration (environment variables)

These can also go in a `.env` file in the folder you start the app from; real environment variables win.

| Variable | Purpose |
|---|---|
| `SERPAPI_KEY` | Enables the SerpAPI Google Flights source (the only live source) |
| `SERPAPI_MONTHLY_LIMIT` (90), `SERPAPI_CACHE_MINUTES` (360), `SERPAPI_MAX_DATES` (1) | Free-tier quota protection |
| `FLIGHTAGG_SOURCES` | Comma list (`demo,serpapi`); default is `serpapi` when `SERPAPI_KEY` is set, else `demo` |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Creates the admin account at startup (password 8+ characters). An existing account with that email becomes admin and keeps its password |
| `FLIGHTAGG_RESULT_CACHE_SECONDS` (90) | In-process cache of finished searches (0 disables); filters/sorts reuse it |
| `SECRET_KEY`, `BASE_URL` | Session signing key (random each start if unset); URL used in email links (default: the address you opened the app at, or `http://127.0.0.1:PORT` for background alerts). An `https://` `BASE_URL` also marks the session cookie Secure |
| `SMTP_HOST/PORT/USER/PASS/FROM` | Real email (port 587 by default). Without `SMTP_HOST`, emails are appended to `outbox.log` (`FLIGHTAGG_OUTBOX` changes the file) |

## Layout

- `flightagg/sources/` - one module per data source (`demo`, `serpapi`); add one by implementing `FlightSource.search` and registering it in `sources/__init__.py`.
- `flightagg/collector.py` - runs sources in parallel, retries each failed source up to 3 times (permanent errors are not retried), 10 s time budget (up to 30 s when SerpAPI is enabled), drops bad data, dedupes, records price history; one failing source never blocks others.
- `flightagg/app.py` - REST API (auth, search, saved searches, reports, admin); `auth.py` - accounts and password reset; `query.py` - search parameters, filtering, sorting.
- `flightagg/alerts.py`, `mailer.py`, `refresher.py` - price-drop emails and the background refresher.
- `flightagg/db.py` - schema, connection and the API cache/quota store. Other SQL is in `app.py`, `auth.py`, `collector.py`, `alerts.py` and `refresher.py`.
- `flightagg/airports.py` + `flightagg/data/` - free-text airport lookup (cities, states, countries, nicknames, typos, metro groups) over a trimmed OurAirports list; `tools/build_airports.py` regenerates `airports.json`.
- `flightagg/airlines.py` + `flightagg/data/airlines.json` - IATA code from flight number or airline name, official airline site links, logo URLs; `GET /api/flights/<id>/booking` fetches exact offers from airlines or travel sellers when asked (one cached, quota-guarded SerpAPI call) and otherwise returns the airline link.
- `flightagg/static/` - frontend. `tests/test_cases.py` - the test suite.
- `.gitignore` is an allow-list: add a new top-level file or folder to it, or git ignores it.

Setup, config and the TODO list are in [SETUP.md](SETUP.md).

## Limits

No booking/payment, no price prediction. Prices may differ at checkout; converted currencies are estimates.
Respect each data provider's terms of service and quota.
