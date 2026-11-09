# Fellowship Flights (Flight Aggregator)

CS 4090 SE Capstone I - The Fellowship. Compares one-way and round-trip flight prices from
several sources, keeps price history, lets users save searches with a target price and get
emailed on a drop, report bad listings, and gives admins tools to manage data.

Stack: Python 3.10+, Flask, SQLite (to be swapped for a production database), vanilla JS frontend.

## Run

```
pip install -r requirements.txt
python -m flightagg --port 5000                      # web app + background price refresher
python -m flightagg search JFK LHR 2026-12-20        # one CLI search, prints results + source status
python -m pytest tests -q                            # 365 tests, no network
```

With no API keys set, only the offline `demo` source is used (deterministic synthetic flights).

## Configuration (environment variables)

| Variable | Purpose |
|---|---|
| `SERPAPI_KEY` | Enables the SerpAPI Google Flights source |
| `SERPAPI_MONTHLY_LIMIT` (90), `SERPAPI_CACHE_MINUTES` (360), `SERPAPI_MAX_DATES` (1) | Free-tier quota protection |
| `AMADEUS_KEY`, `AMADEUS_SECRET` | Enables the Amadeus source |
| `FLIGHTAGG_SOURCES` | Comma list (`demo,serpapi,amadeus`); default is real sources when keys exist, else `demo` |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Seeds the first admin account at startup |
| `FLIGHTAGG_RESULT_CACHE_SECONDS` (90) | In-process cache of finished searches (0 disables); filters/sorts reuse it |
| `SECRET_KEY`, `BASE_URL` | Session signing key; public URL used in email links |
| `SMTP_HOST/PORT/USER/PASS/FROM` | Real email. Unset: emails are appended to `outbox.log` (`FLIGHTAGG_OUTBOX`) |

## Layout

- `flightagg/sources/` - one module per data source (`demo`, `serpapi`, `amadeus`); add a site by implementing `FlightSource.search`.
- `flightagg/collector.py` - runs sources in parallel, retries, 10 s budget, drops bad data, dedupes, records price history; one failing source never blocks others.
- `flightagg/app.py` - REST API (auth, search, saved searches, reports, admin); `flightagg/alerts.py`, `mailer.py`, `refresher.py` - price-drop emails.
- `flightagg/db.py` - all schema/SQL helpers (the place to touch when changing database).
- `flightagg/airports.py` + `flightagg/data/` - free-text airport lookup (cities, states, countries, nicknames, typos, metro groups) over a trimmed OurAirports list; `tools/build_airports.py` regenerates `airports.json`.
- `flightagg/airlines.py` + `data/airlines.json` - IATA code from flight number or airline name, official airline site links, logo URLs; `GET /api/flights/<id>/booking` lazily fetches exact provider offers (one cached, quota-guarded SerpAPI call).
- `flightagg/static/` - frontend. `tests/` - pytest suite.

Setup, config and the TODO list are in [SETUP.md](SETUP.md).

## Limits

No booking/payment, no price prediction. Prices may differ at checkout; converted currencies are estimates.
Respect each data provider's terms of service and quota.
