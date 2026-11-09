# Portable Web Scraper

This project is a Python terminal scraper with an optional local dashboard. It
searches configured websites, filters listings, tracks prices, and keeps item
history. The shipped defaults track PC hardware, but the same runner can be
retargeted through configuration.

`python -m scraper` polls Reddit
r/buildapcsales, Slickdeals, Woot, Newegg, Micro Center, Best Buy, Amazon, and
eBay for 32GB+ desktop DDR4 RAM, RTX 5060 Ti GPUs, Ryzen 7 5800X3D CPUs, AM4
motherboards with native PCIe 4.0 support (B550/X570/X570S), and CPU+Motherboard
combo/bundle listings pairing the two. eBay is GPU-only (see "eBay source"
below). Matches that clear a $50 discount floor are logged and printed.

What it searches, where it searches, and how it decides a listing is a match all
live in `config.example.json` (the versioned defaults) and `config.json` (your
overrides) - see "Configuration" below. Retargeting it at something else, like
airplane listings or a homework assignment, is a config edit plus, for a
brand-new website, one small parser and adapter registration.

## Quick start

The user-facing runtime is Python 3.10+. Run the command yourself, or wire it
into whatever scheduler you already use. Four retailer adapters use the
installed Chrome, Edge, or Firefox browser through Selenium; you still operate
the scraper with one Python command.

Create `config.json` from the example, install the browser dependency, and run one
of these commands from the checkout root:

```
python -m scraper --dry-run --fixture tests/fixtures/deals-sample.json   # offline, prints matches
python -m scraper --dry-run                                              # live poll, prints matches
python -m scraper                                                        # live poll, logs + notifies
python -m scraper --serve --open                                         # local browser dashboard
python -m pytest tests -q                                                # test suite
```

Windows terminal:

```
Copy-Item config.example.json config.json
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install pytest -r requirements.txt
```

macOS/Linux:

```
cp config.example.json config.json
python3 -m venv .venv
source .venv/bin/activate
python -m pip install pytest -r requirements.txt
```

The scraper itself uses Python's standard library for feeds and matching.
Selenium is only needed for the browser-backed retailer adapters, and it uses a
browser already installed on the machine. No Node.js or Playwright dependency
is required.

The detailed configuration, custom-item examples, website adapter notes, and
dashboard behavior are documented farther down this file.

`--fixture FILE` reads a JSON list of raw deals instead of fetching anything,
which is how the runner is tested and how to sanity-check a config edit offline.
The fixture format is one object per deal with `source`, `id`, `title`, and
optional `price`, `discount`, `url`, `image`, `query` (`query` is only used to
scope an item to one search); a malformed fixture entry fails with a clear
`SourceUnavailable` message rather than a traceback. A dry run still updates
`price-floors.json` and never marks anything seen.

### Prerequisites

Only four of the eight sources need anything beyond Python's standard library:
**Micro Center, Best Buy, Amazon, and eBay** use a real browser because each of
those sites blocks plain HTTP requests. Install the Python dependency once:

```
python -m pip install -r requirements.txt
```

The browser backend tries Chrome, then Edge, then Firefox when `name` is
`"auto"`. Reddit, Slickdeals, Newegg, and Woot need no browser. If Selenium or
a supported browser is missing, the four browser-backed sources report a clear
`SourceUnavailable` error naming the missing piece. They never return a
silently empty result. A dry run prints those messages, so an unavailable source
cannot be mistaken for a search that simply found nothing:

```
source unavailable: MicroCenter:GPU: could not start a system browser: install Selenium and Chrome, Edge, or Firefox...
```

To watch the scraper operate in a visible browser window, set
`runtime.browser` to `{ "name": "chrome", "headless": false }` (or use
`edge`/`firefox`).

### Configuration

`config.example.json` is the versioned default configuration and the documented
shape; `config.json` is yours (gitignored) and is treated as an **overlay** on
top of it. Deep-merged key by key, a config written for an older version of this
scraper keeps working after new keys are added. Arrays replace rather than
append, so shortening `sources.feeds` really does remove entries.

The blocks you'll actually touch:

| Block | What it controls |
| --- | --- |
| `watcher` | Display name and notification title |
| `runtime.sourceTimeoutSec` | Per-source budget before that source is abandoned for the cycle |
| `runtime.priceHistoryMaxPoints` | Maximum observations retained per listing series |
| `runtime.browser` | System browser name (`auto`, `chrome`, `edge`, `firefox`) and headless mode |
| `paths` | State/output filenames (`seen.json`, `deals_log.csv`, `errors.log`, `price-floors.json`, `price-history.json`) |
| `categories` | One entry per search: `query` (what to search for) and `alertUnits` (exact unit count required for the red `[ALERT]` banner, or `null`) |
| `itemIdentifiers` | Optional cross-retailer model identities: category, stable id, display name, and title aliases |
| `sources` | Which sources run, which adapter each uses, per-source options, per-source category limits, for-parts checks, known-harmless error patterns |
| `matching` | `mode` (`pc` or `generic`) and the generic rule set |
| `discountFloor`, `taxRate`, `priceCeilings` | Price gating and the tax used for the "+tax" figure |

#### Adding a category or query

Add an entry under `categories` in `config.json`:

```json
"categories": {
  "PSU": { "query": "1200w power supply", "alertUnits": null }
}
```

That category is then searched on every retailer source, accepted by the
matching allow-list, and gated by `priceCeilings.PSU` if you set one. No code
change is needed for a query change - only for a listing that the built-in PC
matcher can't classify, which is what generic mode is for.

#### Adding a source

Sources are listed, not hardcoded. Feeds (no search term) go in `sources.feeds`;
retailers (searched once per category) go in `sources.retailers`:

```json
"retailers": [
  { "name": "Newegg",      "adapter": "newegg" },
  { "name": "MicroCenter", "adapter": "microcenter" }
]
```

`name` is what shows up in notifications and `errors.log`. `adapter` selects the
implementation in `scraper/sources.py`:

| `adapter` | Source | Needs a browser? |
| --- | --- | --- |
| `reddit` | Reddit r/buildapcsales JSON | no |
| `slickdeals` | Slickdeals Hot Deals RSS | no |
| `woot` | Woot developer feed | no, but needs an API key |
| `newegg` | Newegg search results | no |
| `microcenter` | Micro Center search results | yes |
| `bestbuy` | Best Buy search results | yes |
| `amazon` | Amazon search results | yes |
| `ebay` | eBay search results (Buy It Now, US) | yes |

Per-source options live under `sources.options.<SourceName>`. The two that
matter:

```json
"options": {
  "Reddit": { "subreddit": "buildapcsales", "limit": 50 },
  "Woot":   { "apiKey": null }
}
```

`Woot.apiKey` is the key for Woot's developer feed
(`https://developer.woot.com/feed/Computers`). With no key, Woot reports
`skipped (no Woot API key configured)` instead of failing; the key is read from
config and never printed or logged.

Browser-backed sources accept optional render settings under the same options
block. Runtime defaults are an automatically selected headless system browser,
a 3-second settle, and no selector wait. A slower site can add only the setting
it needs:

```json
"options": {
  "ExampleStore": {
    "browser": {
      "waitMs": 5000,
      "waitFor": ".search-result"
    }
  }
}
```

The browser settings can be supplied once under `runtime.browser` or overridden
per source under `sources.options.<SourceName>.browser`:

| Setting | Meaning |
| --- | --- |
| `name` | `auto` (Chrome, then Edge, then Firefox), or one explicit browser |
| `headless` | `true` by default; set `false` to watch the real browser window |
| `userDataDir` | Optional separate browser profile directory |
| `debuggerAddress` | Optional Chrome/Edge address such as `127.0.0.1:9222` |
| `waitMs` / `waitFor` | Site-specific settle delay or CSS selector |
| `userAgent` | Optional request user-agent override |

`debuggerAddress` attaches to a Chrome/Edge process that was started with remote
debugging enabled. It cannot attach to an ordinary already-running browser
window. Use a separate profile for scraping rather than pointing automation at
your everyday profile, which may be locked or contain private session data.

Two optional per-source knobs: `sources.categories` limits a source to some
categories (`{ "eBay": ["GPU"] }` - a used CPU/RAM/motherboard bought
peer-to-peer can be silently damaged in ways photos won't reveal), and
`sources.silencedErrors` downgrades a known-harmless failure to one clean log
line (Woot's "no API key configured") instead of repeating the raw exception
every cycle.

**Adding a browser-backed website:** write a pure parser that returns
`RawDeal` objects, then register one small `BrowserSearchSource` adapter in
`scraper/sources.py`:

```python
class ExampleStoreSource(BrowserSearchSource):
    def __init__(self, name="ExampleStore", timeout=60, fetch_html=fetch_rendered_html, browser_options=None):
        super().__init__(
            name,
            "https://example.test/search?q={query}",
            parse_example_store_html,
            timeout,
            fetch_html,
            browser_options,
        )

_BROWSER_ADAPTERS["examplestore"] = ExampleStoreSource
```

Then list `{ "name": "ExampleStore", "adapter": "examplestore" }` in
`sources.retailers`. The parser stays fixture-testable without a browser; the
shared Selenium backend handles navigation, waiting, and clear failures. Config
still supplies routing, searches, matching, and notifications for free.

#### Retargeting to a different product (generic matching)

The built-in matcher knows PC parts. For anything else - airplane listings, say,
or a homework assignment's topic - set `matching.mode` to `"generic"` and write
the rules in plain terms:

```json
"matching": {
  "mode": "generic",
  "generic": {
    "categories": {
      "Airplane": {
        "query": "cessna 172 for sale",
        "includeAny": ["cessna 172", "piper pa-28"],
        "includeAll": [],
        "excludeAny": ["for parts", "rc plane", "model kit"],
        "units": { "pattern": "(\\d{2,4})\\s*hp", "label": "hp" }
      }
    }
  }
}
```

`includeAny` needs at least one hit, `includeAll` needs every pattern,
`excludeAny` rejects on any hit; patterns are case-insensitive regular
expressions and empty lists are simply not checked. `units` is optional - when
present, the first capture group of the first hit becomes the deal's `Units` and
`label` becomes `UnitLabel`.

In generic mode this block replaces `categories` entirely: each category is
searched for its own `query` (or for its own name when it has none), the names
here become the allow-list for the whole run, and the first matching category in
config order wins - so `priceCeilings` should use these names too. The shipped
`config.example.json` already contains this Airplane example (inactive while
`mode` is `"pc"`).

Source restrictions remain explicit: the shipped eBay rule is still GPU-only for
the original PC watcher. If the airplane mode should include eBay, add
`"Airplane"` to `sources.categories.eBay` (or remove that entry) in the same
config overlay.

PC mode is the default: the generic matcher only runs when `mode` is explicitly
`"generic"`.

## Categories, price alerts, and record-low notifications

The searches themselves are the `categories` block, and `priceCeilings` caps
them (see `config.example.json`):

```json
"priceCeilings": { "RAM": 150, "GPU": 650, "CPU": 400, "Motherboard": 200, "Bundle": 600 }
```

This caps how expensive a match from Newegg/Micro Center/Best Buy/Amazon/eBay can
be before it's rejected outright - those five sources return raw search
inventory, not curated deals, so most of what they return has no parseable
discount text and would otherwise pass the discount-floor check by default.
Reddit/Slickdeals/Woot are exempt (every item they surface is already somebody's
"this is a deal" post). A missing `priceCeilings` key or category falls back to
no ceiling rather than blocking matches.

RAM matches fail closed to Corsair, G.SKILL, Kingston, Crucial, and
TEAMGROUP/T-FORCE. These manufacturers currently publish lifetime or
limited-lifetime DRAM warranty coverage. An exact 32GB match priced at $150 or
less gets a red-alarm `[ALERT]` banner in the notification. GPU/CPU/Motherboard
matches have no unit-size concept, so they get the same `[ALERT]` banner purely
for clearing their category's price ceiling.

Every matched deal is checked against `price-floors.json`, a running
per-`Category:Condition` record of the lowest price ever seen (starts empty on
first run). A price that beats the existing record gets a starred, all-caps
"RECORD LOW" treatment; a routine match still gets its category and price. The
notification stays text-only; the item-level price history keeps a
parser-provided source image when present.

The same observations are appended to `price-history.json`, capped by
`runtime.priceHistoryMaxPoints`, with one dashboard series per configured item
identifier (or per distinct normalized title when no identifier matches) rather than one
combined CPU/RAM/motherboard bucket. New/used observations for one configured
identity share that dashboard row while each point keeps its condition. Start
`python -m scraper --serve --open`
to see a stock-style dark chart with date/time points, scroll-wheel time-window
zoom, source/site information, product thumbnails, site favicons, record floors,
ranked duplicate/stale-data warnings, and a click-pinned pop-up containing the exact observation and listing link. Each item also gets a small statistical
estimate of its next observation date and price (linear trend plus median poll
cadence); it is a trend aid, not a guarantee. The dashboard is read-only; keep
the scraper running separately to build the history. If an older
`deals_log.csv` already exists, the first poll seeds the new history from it
and splits distinct titles into separate item series while merging repeated
titles from different URLs. Add aliases to the
editable `itemIdentifiers` list when different retailer listings are the same
physical model; for example, all 5800X3D CPU listings use one series.

**Upgrading an existing install:** `deals_log.csv`'s header is fixed at creation
time - new rows are written using whatever columns the file already has, so a
column added later is silently blank for old files. If you have a `deals_log.csv`
from before the `Condition`/`IsNewLow` columns existed, delete it (or rename it
to keep the history) so a fresh one gets created with the full header.

## eBay source

eBay is scraped the same way as Micro Center/Best Buy/Amazon (no credentials,
fetched through the configured system browser). The search URL applies `LH_BIN=1` (Buy It Now
only - an auction's current bid isn't the price you'd actually pay) and
`LH_PrefLoc=1` (item location: US).

**GPU only.** Unlike Newegg/Micro Center/Best Buy/Amazon, eBay is queried for the
GPU category only (see `sources.categories` in `config.example.json`, which the
runner reads instead of a hardcoded category guard) - a used CPU/RAM/motherboard
bought peer-to-peer can be silently damaged (bent pins, degraded memory cells,
blown capacitors) in ways photos and a listing description won't reveal, unlike
a GPU whose condition is easy to judge. This also cuts eBay's per-poll runtime,
since each near-final candidate costs one extra browser page load for the
Layer 2 for-parts check.

**Seller reputation.** eBay shows each seller's real feedback percentage and
review count right on the search card (e.g. "99.9% positive (39.7K)"), present
on ~90% of real listings - the eBay adapter requires >=98% positive AND >=50
reviews (the review-count floor matters on its own: a seller with 2 reviews
showing 100% isn't a meaningful signal yet). No feedback data found at all fails
closed (rejected), same posture as the for-parts gates.

**Broken/for-parts filtering:** eBay is a peer-to-peer marketplace, so a
listing's condition and its free-text description are set independently by the
seller - a listing can say "Used" while the description admits it's actually
broken. Two layers catch this. Layer 1, in `parse_ebay_html`, scans both the
title and eBay's own visible condition text (e.g. "Pre-Owned"/"For parts or not
working", shown right in the search results) for phrases like "for parts", "not
working", "broken", "as-is", "no power", "won't boot", "cracked", "dead", "for
repair", "parts only", "non-functional". Layer 2,
`EbaySource.item_is_for_parts`, fetches the item's actual seller-written
description and scans that too, but only for whichever items already passed
every other filter (category, whole-system exclusion, price ceiling) - one extra
browser page load per near-final candidate, not every search result. The keyword
list lives in `is_for_parts_listing` in `scraper/matching.py` and can be extended
if a mislabeled listing slips through. Layer 2 fails closed (treats a fetch
failure as for-parts) rather than risking a broken item slipping through on a
transient error.

The description trick: eBay's item page has the description inside an iframe,
but that iframe's `src` (`https://itm.ebaydesc.com/itmdesc/<itemId>`) is itself a
complete, directly-fetchable standalone page - no need to load the parent item
page or extract iframe content.

**Price includes shipping.** eBay shows shipping cost separately on each card
("+$X.XX delivery" or "Free delivery") - the adapter adds it to the item price,
so `Price` for an eBay deal reflects what you'd actually pay, not just the
sticker price.

## Files

`deals_log.csv` accumulates every matched deal; `errors.log` accumulates
per-source fetch failures; `seen.json` is dedupe state - delete it to re-notify
on everything currently live; `price-floors.json` tracks record-low prices per
category/condition; `price-history.json` stores item-level observations,
source URLs, parser-provided image URLs, and the timestamps shown in the
dashboard.

| Path | Role |
| --- | --- |
| `scraper/` | The whole runtime: config, matching, pricing, state, notify, sources, runner |
| `scraper/browser.py` | Lazy Selenium renderer for an installed system browser |
| `scraper/web.py` | Read-only local browser dashboard for price history and record lows |
| `requirements.txt` | Optional Selenium dependency for browser-backed sources |
| `tests/` | pytest suite and captured HTML/JSON fixtures |
| `config.example.json` | Versioned default configuration |

The ignored state files stay with your local checkout but are not part of a
portable source upload. Copy `config.example.json` to `config.json` on a new
machine and keep any personal API keys in that ignored file. The repository
contains no required machine-specific absolute paths.

The runtime is portable: state files are resolved relative to the checkout that
contains the Python package, and browser selection is configured as a browser
name rather than a machine-specific executable path. There are no machine-
specific Windows home paths in the runtime. Use relative filenames in `paths`
when moving the folder; explicit absolute paths remain available as a deliberate
per-machine override.

## Known limitations

- **Woot** reports `skipped (no Woot API key configured)` until you add
  `sources.options.Woot.apiKey`.
- **Micro Center, Best Buy, Amazon, and eBay** each block plain HTTP scraping
  (Cloudflare JS challenge, Akamai TLS-layer block, an anti-bot block page, and a
  403 respectively). All four are fetched through the configured system browser
  instead. This
  is a point-in-time result, not a permanent guarantee: if any of these sites
  re-hardens its bot detection against the selected system browser specifically, the likely
  failure mode is **silent** - a still-valid HTML page with zero matching product
  cards, not a thrown exception - so it shows up as that source quietly going
  quiet rather than as a new line in `errors.log`. Worth a manual spot-check if
  one of these sources stops producing matches for an extended stretch. eBay's
  card markup (class names like `s-card__title`) is also more volatile than the
  other three's, since it's eBay's actively-iterated search UI rather than a more
  static product-listing template.
- **Reddit returned HTTP 403 (Blocked) from the machine this was developed on**,
  so the Reddit adapter is verified against the captured payload in
  `tests/fixtures/reddit.json`, not against a live poll. Slickdeals' live RSS
  feed was verified live (25 items) and works.
- Fetching the browser-backed sources is noticeably slower per poll than plain
  HTTP (each render takes several seconds to let the page render and any
  challenge clear, across up to 5 categories x 4 sources, plus one more render
  per near-final eBay candidate for the Layer 2 check). Selenium Manager may
  download a matching driver the first time a browser is used.
- **Per-source timeout.** `runtime.sourceTimeoutSec` is passed to the live feed
  HTTP calls and to the Selenium page load; there is no separate hard
  wall-clock budget that abandons a hung source mid-cycle.
- The CLI exits **1** on a config/startup failure. Per-source failures never fail
  the run - they are logged, and a dry run also prints them.

The dashboard groups listings by the category assigned by the editable
`categories` block (or `matching.generic.categories` in generic mode). Change
those names and matching rules in `config.json` to retarget the groups; use the
dashboard search and category filter to narrow them without changing code. The
editable `itemIdentifiers` list controls cross-retailer model deduplication.

### Dashboard controls and product review

Scroll over the plot to zoom around the pointer, or use **+**, **−**, and
**Reset zoom**. Dates/times use your browser's local timezone. A sparse time
window keeps a connecting line between neighboring recorded observations; it
does not create new samples. The record floor is the selected product's lowest
recorded price, including the conditions listed in Selected item.

The collapsed **Data review** panel ranks possible duplicate pairs separately
from already-grouped titles and excluded historical listings. Similarity is only
a review hint: vague titles stay separate, and raw JSON/CSV records are unchanged.
Search includes the original titles and all sources within a product group.

`itemIdentifiers` supports `includeAll`, `includeAny`, and `excludeAny` regex
lists as an alternative to simple `aliases`. Pattern-rule names are display-only;
the first matching rule wins. Use capacity, edition, and color exclusions to keep
different SKUs separate. The defaults include rules based on the saved ASUS,
MSI, PNY, and Gigabyte listings. If your `config.json` defines `itemIdentifiers`,
its whole list replaces the defaults; copy the relevant new rules into that list.

After code/config changes, restart `python -m scraper --serve --open` and reload
the page (Refresh reloads data, not Python code).
