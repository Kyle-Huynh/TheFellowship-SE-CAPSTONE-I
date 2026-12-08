# Running it locally

Quick guide to get Fellowship Flights going on your own machine.

## 1. Install

You need Python 3.10 or newer.

```
pip install -r requirements.txt
```

## 2. Put your SerpAPI key somewhere

Easiest way: make a file called `.env` in the repo root and add

```
SERPAPI_KEY=your_key_here
```

`.env` is gitignored so the key won't get pushed. You can also just set it in your terminal instead:

```
# PowerShell
$env:SERPAPI_KEY="your_key_here"
# bash / mac / linux
export SERPAPI_KEY=your_key_here
```

Get a free key at https://serpapi.com (the free plan listed 250 searches a month in December 2026; the app
stops itself at 90 unless you raise `SERPAPI_MONTHLY_LIMIT`).
No key? It still runs, just on fake demo flights (set `FLIGHTAGG_SOURCES=demo` to force that).

## 3. Start it

```
python -m flightagg --port 5000
```

Open http://localhost:5000, make an account, search a route a few weeks out.

Want an admin account (reports, editing listings, price records)? Add these to `.env` before starting
(the password needs at least 8 characters or the app will not start):

```
ADMIN_EMAIL=you@example.com
ADMIN_PASSWORD=something-long
```

Emails (password reset, price alerts) don't actually send unless you set `SMTP_HOST` and the other
`SMTP_*` vars. They get written to `outbox.log` instead, which is fine for testing.

Quick check without the website:

```
python -m flightagg search JFK LHR 2026-12-20
```

## Things you might want to tweak

All of these are environment variables (put them in `.env`):

| What | Variable | Default |
|---|---|---|
| Which sources run | `FLIGHTAGG_SOURCES` | `serpapi` if `SERPAPI_KEY` is set, else `demo` |
| Max SerpAPI calls per month (safety stop) | `SERPAPI_MONTHLY_LIMIT` | 90 |
| How long a SerpAPI result is reused | `SERPAPI_CACHE_MINUTES` | 360 |
| How many dates of a window get searched (your picked date first, then the nearest) | `SERPAPI_MAX_DATES` | 1 |
| Keep logins across restarts | `SECRET_KEY` | random each start |
| Link used inside emails; an `https://` address also marks the sign-in cookie Secure | `BASE_URL` | the address you opened the app at (background alerts: http://127.0.0.1:PORT) |

Every new route + date + cabin + traveler count costs one SerpAPI search, and a round trip costs two
(repeats inside the cache window are free). The "Book with" popup on a flight costs one extra search,
reused for up to an hour. The background checks of tracked searches use searches too: up to about 60 a
month for each tracked route and date range at the default 720 minute interval
(`python -m flightagg --refresh-minutes N`, 0 turns it off).

A source gets one try plus up to 3 retries. A search has a 10 second time budget, up to 30 seconds when
SerpAPI is enabled.

## Tests

```
pip install pytest
python -m pytest tests -q
```

37 tests, one for each test case in section 6 of the project document (`tests/test_cases.py`). Use
`python -m pytest` as written; plain `pytest` can't find the `flightagg` package.
No network or keys needed. If you're on a machine with the `rtk` hook and it prints
"No tests collected", run `rtk proxy python -m pytest tests -q` instead.

## Known rough edges / TODO

- With SerpAPI, a flexible (+/- 3 days) search only looks up the date you picked because of the quota. A
  tracked route's date range is only auto-checked on its earliest date. `SERPAPI_MAX_DATES` raises this.
- Round trips are priced as two one-way fares, and an alert watches one direction: tracking a leg of a
  round trip follows that leg's price per traveler, not the round-trip total.
- If an airline changes a departure time, tracking of that one flight stops.
- A route alert only repeats when the price drops below the last one sent, while that flight is still
  upcoming. If its price goes back up, or an admin deletes a bad price record instead of removing the
  listing, the route stays quiet until something is cheaper still.
- The login limit is kept in memory per email and IP. Behind a tunnel or proxy everyone shares one IP, so
  someone could lock another person's account for 15 minutes.
- Price history saved before December 8, 2026 from searches with 2+ travelers holds the total price, not
  the per-traveler price. Delete `flights.db` to start clean.
- Policies (carry-on, cancellation, pets) are mostly "unavailable" with SerpAPI data.
- "Go to provider" on live flights opens a "Book with" list (airlines and travel sellers) plus the airline
  website. The airline link is its home page; only United and Ryanair have a real search deep link so far
  (add more in `flightagg/data/airlines.json`), and unknown airlines fall back to Google Flights. The
  "Book with" list has no automated test; it has been checked with live data, including that its prices
  for 2 travelers are the total for both.
- The automated tests cover only the document's test cases: nothing tests the SerpAPI source, the
  collector's retries and time budget, the background refresher or airport name matching.
- FX rates are a hard-coded table, not live.
- Airline logos are hot-linked from Google/SerpAPI. Could cache them on our side.
- Frontend wasn't tested on real touch devices or with a screen reader.
- Price alerts / refresher only run while the server is up (no separate worker yet).
