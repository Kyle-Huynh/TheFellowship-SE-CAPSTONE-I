# Running it locally

Quick guide to get Fellowship Flights going on your own machine.

## 1. Install

You need Python 3.10 or newer.

```
pip install -r requirements.txt
```

## 2. Put your SerpAPI key somewhere

Easiest way: make a file called `.env` in the repo root (copy `.env.example`) and add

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

Get a free key at https://serpapi.com (free plan is roughly 100 searches a month).
No key? It still runs, just on fake demo flights (set `FLIGHTAGG_SOURCES=demo` to force that).

## 3. Start it

```
python -m flightagg --port 5000
```

Open http://localhost:5000, make an account, search a route a few weeks out.

Want an admin account (reports, price records)? Add these to `.env` before starting:

```
ADMIN_EMAIL=you@example.com
ADMIN_PASSWORD=something-long
```

Emails (password reset, price alerts) don't actually send unless you set the `SMTP_*` vars. They get
written to `outbox.log` instead, which is fine for testing.

Quick check without the website:

```
python -m flightagg search JFK LHR 2026-12-20
```

## Things you might want to tweak

All of these are environment variables (put them in `.env`):

| What | Variable | Default |
|---|---|---|
| Which sources run | `FLIGHTAGG_SOURCES` | real ones if keys exist, else `demo` |
| Max SerpAPI calls per month (safety stop) | `SERPAPI_MONTHLY_LIMIT` | 90 |
| How long a SerpAPI result is reused | `SERPAPI_CACHE_MINUTES` | 360 |
| How many dates of a window get searched | `SERPAPI_MAX_DATES` | 1 |
| Keep logins across restarts | `SECRET_KEY` | random each start |
| Link used inside emails | `BASE_URL` | http://localhost:PORT |

Every new route + date costs one SerpAPI search (repeats inside the cache window are free). The
"Book with" popup on a flight costs one extra search the first time it's opened.

## Tests

```
python -m pytest tests -q
```

No network or keys needed. If you're on a machine with the `rtk` hook and it prints
"No tests collected", run `rtk proxy python -m pytest tests -q` instead.

## Known rough edges / TODO

- **Real database.** It's SQLite (`flights.db`) for now. All the SQL lives in `flightagg/db.py` and a few
  other modules, so moving to Postgres or similar is mostly there. Needs real migrations too.
- Flexible dates (+/- 3 days) only search the first date because of the SerpAPI quota.
- Flight durations are a bit off since SerpAPI gives local times with no timezone.
- Policies (carry-on, cancellation, pets) are mostly "unavailable" with SerpAPI data.
- "Go to provider" links to the airline's home page, only United and Ryanair have a real search deep link
  so far. Add more in `flightagg/data/airlines.json`. The "Book with" popup is only tested against a
  fake response, check it with a real one.
- No rate limiting on login / password reset yet, and the session cookie isn't marked Secure.
- FX rates are a hard-coded table, not live.
- Airline logos are hot-linked from Google/SerpAPI. Could cache them on our side.
- Amadeus source exists but has never been tested with real keys.
- Frontend wasn't tested on real touch devices or with a screen reader.
- Price alerts / refresher only run while the server is up (no separate worker yet).
