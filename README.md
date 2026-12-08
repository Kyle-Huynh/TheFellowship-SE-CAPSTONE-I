# Fellowship Flights (Flight Aggregator)

CS 4090 SE Capstone I - The Fellowship. Searches one-way and round-trip flights from several
airlines in one place, keeps price history, emails users when a fare reaches their target price,
takes reports of bad listings, and gives admins tools to manage data.

## Requirements

- Python 3.10 or newer. The stack is Flask, SQLite and plain JavaScript (no build step).
- A SerpAPI key if you want live fares (optional).

## Install

```
pip install -r requirements.txt
```

## Run

```
python -m flightagg --port 5000
```

Open http://localhost:5000, make an account and search a route a few weeks out. The same process runs
the web app and the background price checks. Data is kept in `flights.db`; `--db PATH` picks another file.

One search without the website (use a future date); prints the results and each source's status:

```
python -m flightagg search JFK LHR 2026-12-20
```

### .env and the admin account

Put settings in a file called `.env` in the folder you start the app from (the repo root). It is
gitignored, so keys won't get pushed. Real environment variables win over it.

```
SERPAPI_KEY=your_key_here
ADMIN_EMAIL=you@example.com
ADMIN_PASSWORD=something-long
```

`ADMIN_EMAIL` and `ADMIN_PASSWORD` create the admin account at startup. A new account needs a password of
at least 8 characters or the app will not start. An existing account with that email becomes admin and keeps
its password.

Emails (password reset, price alerts) are not really sent unless `SMTP_HOST` is set. They are added to
`outbox.log` instead, which is fine for testing.

### Demo flights or live fares

Without a key the app uses the offline `demo` source: made-up airlines, the same schedule for the same
route and date, prices that drift by the hour, and booking links that do not open.
`FLIGHTAGG_SOURCES=demo` forces it.

With `SERPAPI_KEY` set, fares come from SerpAPI (Google Flights results), the only live source. Get a key at
https://serpapi.com (the free plan listed 250 searches a month in December 2026; the app stops itself at 90
unless you raise `SERPAPI_MONTHLY_LIMIT`). What uses up searches:

- Each new route + date + cabin + traveler count costs one, a round trip two. Repeats inside the cache
  window are free.
- The "Book with" popup on a flight costs one more, reused for up to an hour.
- Background checks: up to about 60 a month for each tracked route and date range at the default interval.

### Price alerts while the app is closed

Alerts are checked after a new search, and in the background while the server runs (every 15 minutes on demo
data, every 720 with SerpAPI; `--refresh-minutes N`, 0 turns it off).

`python -m flightagg refresh [--db PATH]` does one check and exits, so Windows Task Scheduler can send alerts
while the web app is closed. For example, every 12 hours (Command Prompt, with your own repo path):

```
schtasks /Create /TN FlightRefresh /SC HOURLY /MO 12 /TR "cmd /c cd /d C:\path\to\repo && python -m flightagg refresh >> refresh.log 2>&1"
```

- The task must work in the repo folder (the `cd /d` part), where `flights.db`, `.env` and `outbox.log` are.
  If the path has spaces, put `\"` before and after it.
- With SerpAPI each run spends searches: one for each tracked route and date range (per date searched),
  unless a cached result is younger than `SERPAPI_CACHE_MINUTES`.
- `python` must be on the PATH, and a task made this way runs only while you are signed in to Windows.
- The running web app already checks on its own; if both check at the same moment an email can be sent twice.
- Unsubscribe links in these emails use `BASE_URL` (default http://127.0.0.1:5000) and open only while the
  app is running.
- Remove the task with `schtasks /Delete /TN FlightRefresh`.

## Test

```
pip install pytest
python -m pytest tests -q
```

37 tests, one for each test case in section 6 of the project document (`tests/test_cases.py`). They use demo
flights, a temporary database and a fake mailer, so no keys or network are needed. Use `python -m pytest` as
written; plain `pytest` can't find the `flightagg` package. If you're on a machine with the `rtk` hook and it
prints "No tests collected", run `rtk proxy python -m pytest tests -q` instead.

## What it does

- **Accounts:** register, sign in and out, reset a password by email. You must be signed in to search.
  For one email from one address, 5 failed sign-ins in 15 minutes or 3 reset requests in an hour block
  further tries for a while.
- **Search:** one way or round trip (two one-way searches, priced per direction), cabin, travelers, flexible
  dates (+/- 3 days), currency. Show Best, Cheapest or Fastest first; filter by price, stops, departure time
  and airline.
- **Flight info:** times, stops, price, policies when the source has them, and a 7-day price history.
- **Booking** happens on the airline's or travel seller's own site; the app only links there.
- **Tracking:** **Track price** on a flight watches that flight, or any flight on the route that day (same
  cabin, no more stops than that one). **Track a route** on the Saved searches page needs no search first and
  has optional dates, airline, max stops and cabin. A latest date in the past or an unknown airline name is
  refused. Searches can be paused, deleted, or turned off with the link in the alert email.
- **Alerts:** you set a target price per traveler in USD and get one email for each price drop. While the
  price stays within the target, only a price below the last emailed one sends another; if it goes above the
  target and later comes back, you are emailed again. A route search emails at most one flight per check, the
  cheapest match. An alert watches one direction. A single tracked flight is followed if its departure time
  changes on the same date.
- **Report** a listing that looks wrong.
- **Admin:** dismiss a report or remove the listing, hide or unhide flights, delete bad price records (alerts
  sent about that price are forgotten too), and **Edit** a listing: airline, stops, carry-on, cancellation,
  pets, provider link, hidden. Flight number, cabin, route and times cannot be edited. Edited fields are kept
  when prices refresh.
- **Browser protection:** responses carry a Content-Security-Policy and headers against framing and content
  sniffing.

## Configuration

Environment variables, or lines in `.env`.

| Variable (default) | Purpose |
|---|---|
| `SERPAPI_KEY` | Turns on the SerpAPI source |
| `FLIGHTAGG_SOURCES` | Comma list (`demo,serpapi`); default is `serpapi` when `SERPAPI_KEY` is set, else `demo` |
| `SERPAPI_MONTHLY_LIMIT` (90) | The app stops calling SerpAPI after this many searches in a month |
| `SERPAPI_CACHE_MINUTES` (360) | How long a SerpAPI result is reused |
| `SERPAPI_MAX_DATES` (1) | How many dates of a window get searched (your picked date first, then the nearest) |
| `FLIGHTAGG_RESULT_CACHE_SECONDS` (90) | Finished searches are kept this long, so filters and sorts reuse them (0 turns it off) |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Creates the admin account at startup |
| `SECRET_KEY` (random each start) | Set it to keep people signed in across restarts |
| `BASE_URL` | Address used in email links. Default: the address you opened the app at; background checks use `http://HOST:PORT` from the server's options (`http://127.0.0.1:5000` by default and for `refresh`). An `https://` address also marks the sign-in cookie Secure |
| `SMTP_HOST`, `SMTP_PORT` (587), `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM` | Real email |
| `FLIGHTAGG_OUTBOX` (`outbox.log`) | Where emails go when `SMTP_HOST` is not set |

## Layout

- `flightagg/__main__.py` - the commands: run the server, `search`, `refresh`.
- `flightagg/sources/` - one module per data source (`demo`, `serpapi`); add one by implementing `FlightSource.search` and registering it in `sources/__init__.py`.
- `flightagg/collector.py` - runs sources in parallel, retries each failed source up to 3 times (permanent errors are not retried), 10 s time budget (up to 30 s when SerpAPI is enabled), drops bad data, dedupes, records price history; one failing source never blocks others.
- `flightagg/app.py` - REST API (auth, search, saved searches, reports, admin) and security headers; `auth.py` - accounts and password reset; `query.py` - search parameters, filtering, sorting.
- `flightagg/alerts.py`, `mailer.py`, `refresher.py` - price-drop emails and the background checks.
- `flightagg/db.py` - schema, connection and the API cache/quota store. Other SQL is in `app.py`, `auth.py`, `collector.py`, `alerts.py` and `refresher.py`.
- `flightagg/airports.py` + `flightagg/data/` - free-text airport lookup (cities, states, countries, nicknames, typos, metro groups) over a trimmed OurAirports list; `tools/build_airports.py` regenerates `airports.json`.
- `flightagg/airlines.py` + `flightagg/data/airlines.json` - IATA code from flight number or airline name, official airline site links, logo URLs. `GET /api/flights/<id>/booking` fetches exact offers from airlines or travel sellers when asked (one cached, quota-guarded SerpAPI call) and otherwise returns the airline link.
- `flightagg/static/` - frontend. `tests/test_cases.py` - the test suite.
- `.gitignore` is an allow-list: add a new top-level file or folder to it, or git ignores it.

## Known limits / TODO

- No booking or payment, no price prediction. Prices may differ at checkout. Respect each data provider's
  terms of service and quota.
- Converted currencies are estimates from a hard-coded rate table, not live rates.
- With SerpAPI, a flexible (+/- 3 days) search only looks up the date you picked because of the quota, and a
  tracked route's date range is only auto-checked on its earliest date. `SERPAPI_MAX_DATES` raises this.
- Round trips are priced as two one-way fares: tracking one leg follows that leg's price per traveler, not
  the round-trip total.
- A tracked flight is not followed to another date or flight number. A route alert is not moved to a retimed
  flight, so until the old departure time passes the route only emails a lower price.
- An alert is forgotten when the app sees its flight priced above the target. So a price hovering around the
  target can send repeated emails, and a route can then email another flight that was already within the
  target. Only 1-traveler searches and background checks reset an alert.
- If the alerted flight just drops out of the results (for example sold out), a route stays quiet until
  something cheaper appears or that departure time passes.
- If a source keeps returning a price an admin deleted, it is emailed again; remove the listing instead.
  Deleting an old record does not reach an alert that has since moved to a new departure time.
- `refresh` does not report failing sources: it can print "0 alert(s) sent" when every source failed. Check
  with `python -m flightagg search`. Running it just as the server is checking could send an email twice.
- There is no always-on worker: while the app is closed, alerts come only from a scheduled `refresh`.
- The login limit is kept in memory per email and IP, so a restart clears it. Behind a tunnel or proxy
  everyone shares one IP, so someone could lock another person's account for 15 minutes.
- Price history saved before December 8, 2026 from searches with 2+ travelers holds the total price, not
  the per-traveler price. Delete `flights.db` to start clean.
- Policies (carry-on, cancellation, pets) are mostly "unavailable" with SerpAPI data.
- "Go to provider" on live flights opens a "Book with" list (airlines and travel sellers) plus the airline
  website. The airline link is its home page; only United, Ryanair and Frontier have a search deep link so far
  (add more in `flightagg/data/airlines.json`), and unknown airlines fall back to Google Flights. The
  "Book with" list has no automated test; it has been checked with live data, including that its prices
  for 2 travelers are the total for both.
- The automated tests cover only the document's test cases: nothing tests the SerpAPI source, the
  collector's retries and time budget, background checks and `refresh`, alerts after a price rise or a new
  departure time, the security headers, or airport name matching.
- Airline logos are hot-linked from Google/SerpAPI (so the Content-Security-Policy allows images from any
  `https` site). Could cache them on our side.
- Keyboard use, the accessibility tree and touch were checked in headless Chrome with an emulated phone. Not
  tested with a real screen reader or real touch devices. Some grey and coral text is below 4.5:1 contrast.
