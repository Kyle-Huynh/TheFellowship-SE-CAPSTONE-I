"""Source adapters: where raw listings come from.

Every adapter returns a list of ``RawDeal``. Four kinds live here:

* **Live feeds** (Reddit, Slickdeals, Woot) - plain HTTP JSON/RSS through the
  standard library. Woot needs an API key in ``sources.options.Woot.apiKey``.
* **Retailer searches** (Newegg, Micro Center, Best Buy, Amazon, eBay) - one
  search per category. Newegg answers a plain HTTP GET; the other four use the
  installed system browser through the lazy Selenium backend. That keeps the
  user-facing command a single ``python -m scraper``; a missing browser or
  Selenium package raises ``SourceUnavailable`` with a readable message rather
  than quietly returning nothing.
* **Fixture** (``--fixture FILE``) - canned deals for offline dry runs.
* **Unavailable** - a configured adapter this build does not know. Always
  raises ``SourceUnavailable``; never a silent empty result.

Each site's markup gets its own pure ``parse_*_html`` function so the parser
contract is testable straight from the captured fixtures, with no browser
involved. Browser-backed sites use ``BrowserSearchSource``: provide a URL
template, parser, and optional render waits, then register the adapter in
``_BROWSER_ADAPTERS``. That is the whole extension point.
"""

from __future__ import annotations

import html as html_module
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass

from .browser import BrowserError, fetch_rendered_html
from .matching import is_for_parts_listing

DEFAULT_REDDIT_SUBREDDIT = "buildapcsales"
# Reddit asks clients to identify themselves. Neutral by default; override with
# sources.options.Reddit.userAgent in config.json.
DEFAULT_REDDIT_USER_AGENT = "DealsScraper/1.0"
# Retailers and feeds routinely 403 the bare "Python-urllib/3.x" agent (verified
# against Slickdeals: 403 with the default agent, 200 with a normal one).
DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DealsScraper/1.0"
WOOT_FEED_URL = "https://developer.woot.com/feed/Computers"
EBAY_DESCRIPTION_URL = "https://itm.ebaydesc.com/itmdesc/{item_id}"

WOOT_KEY_HINT = (
    "skipped (no Woot API key configured): set sources.options.Woot.apiKey in "
    "config.json to enable the Woot feed"
)


class SourceUnavailable(Exception):
    """A configured source has no working adapter right now."""


@dataclass(frozen=True)
class RawDeal:
    """One raw listing, before matching."""

    source: str
    id: str
    title: str
    price: float | None = None
    discount: float | None = None
    url: str | None = None
    image: str | None = None
    # Only fixtures use this: which search this item answers.
    query: str | None = None

    @classmethod
    def from_mapping(cls, data: dict) -> "RawDeal":
        """Build from a loose dict, tolerating missing or oddly-cased keys."""
        lookup = {str(key).lower(): value for key, value in data.items()}

        def value(key):
            return lookup.get(key)

        return cls(
            source=str(value("source") or ""),
            id=str(value("id") or ""),
            title=str(value("title") or ""),
            price=_number(value("price")),
            discount=_number(value("discount")),
            url=value("url"),
            image=value("image"),
            query=value("query"),
        )


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    try:
        return round(float(str(value).replace("$", "").replace(",", "").strip()), 2)
    except ValueError:
        return None


def _html_unescape(text: str) -> str:
    return html_module.unescape(text or "")


def _strip_tags(text: str) -> str:
    """Flatten an HTML fragment to readable text, entities decoded."""
    return _html_unescape(re.sub(r"<[^>]+>", " ", text or ""))


# --- Transport --------------------------------------------------------------


def _default_fetch_text(url: str, timeout: float, headers: dict | None = None) -> str:
    merged = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "*/*"}
    merged.update(headers or {})
    request = urllib.request.Request(url, headers=merged)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


def fetch_json(url: str, timeout: float, headers: dict | None = None):
    return json.loads(_default_fetch_text(url, timeout, headers))


# --- Live feeds -------------------------------------------------------------


def parse_reddit_payload(payload: dict) -> list[RawDeal]:
    """Map Reddit's ``/new.json`` listing into raw deals (pure, fixture-testable)."""
    deals = []
    for child in ((payload or {}).get("data") or {}).get("children") or []:
        post = child.get("data") or {}
        image = None
        thumbnail = post.get("thumbnail") or ""
        if isinstance(thumbnail, str) and thumbnail.startswith(("http://", "https://")):
            image = thumbnail
        else:
            preview = (post.get("preview") or {}).get("images") or []
            source = (preview[0] or {}).get("source") if preview else None
            if source and source.get("url"):
                # Reddit HTML-entity-encodes ampersands in preview URLs.
                image = _html_unescape(source["url"])
        deals.append(
            RawDeal(
                source="Reddit",
                id=str(post.get("id") or ""),
                title=str(post.get("title") or ""),
                url=f"https://www.reddit.com{post.get('permalink') or ''}",
                image=image,
            )
        )
    return [deal for deal in deals if deal.id and deal.title]


def parse_slickdeals_rss(xml_text: str) -> list[RawDeal]:
    """Map the Slickdeals Hot Deals RSS feed into raw deals (pure)."""
    root = ElementTree.fromstring(xml_text)
    deals = []
    for item in root.iter("item"):
        fields = {}
        for child in item:
            fields[child.tag.split("}")[-1]] = child.text or ""
        encoded = fields.get("encoded") or ""
        image = None
        marker = '<img src="'
        if marker in encoded:
            image = encoded.split(marker, 1)[1].split('"', 1)[0]
        title = _html_unescape(fields.get("title") or "")
        guid = _html_unescape(fields.get("guid") or "")
        if title and guid:
            deals.append(
                RawDeal(
                    source="Slickdeals",
                    id=guid,
                    title=title,
                    url=_html_unescape(fields.get("link") or ""),
                    image=image,
                )
            )
    return deals


def parse_woot_payload(payload: dict) -> list[RawDeal]:
    """Map Woot's ``/feed/<name>`` response into raw deals (pure).

    Prices are nested ``Minimum``/``Maximum`` objects, not flat numbers, and the
    discount is the gap between the list and sale minimums.
    """
    deals = []
    for item in (payload or {}).get("Items") or []:
        sale_price = _nested_minimum(item.get("SalePrice"))
        list_price = _nested_minimum(item.get("ListPrice"))
        discount = round(list_price - sale_price, 2) if list_price and sale_price and list_price > sale_price else None
        deals.append(
            RawDeal(
                source="Woot",
                id=str(item.get("OfferId") or ""),
                title=str(item.get("Title") or ""),
                price=sale_price,
                discount=discount,
                url=item.get("Url"),
                image=item.get("Photo"),
            )
        )
    return [deal for deal in deals if deal.id and deal.title]


def _nested_minimum(value):
    if not isinstance(value, dict):
        return _number(value)
    return _number(value.get("Minimum"))


# --- Retailer parsers (pure: HTML in, RawDeals out) -------------------------

NEWEGG_CARD_PATTERN = re.compile(
    r'<a href="([^"]+)" class="item-title"[^>]*>(?:<span[^>]*>([^<]*)</span>)?([^<]+)</a>'
    r'.*?class="price-current"><span class="price-current-label"></span>\$<strong>([\d,]+)</strong><sup>\.(\d{2})</sup>',
    re.S,
)
NEWEGG_IMAGE_PATTERN = re.compile(r'item-img[^>]*>\s*<img[^>]+src="([^"]+)"')


def parse_newegg_html(html: str) -> list[RawDeal]:
    """Parse a Newegg search-results page.

    The thumbnail always sits before its own card's title anchor, so the image
    search is scoped to the chunk between the previous card's anchor and this
    one. A card with no image therefore gets ``None`` instead of stealing its
    neighbour's, and a card with no parseable price is skipped rather than
    paired with someone else's.
    """
    html = html or ""
    matches = list(NEWEGG_CARD_PATTERN.finditer(html))
    deals = []
    for index, match in enumerate(matches):
        url, label, title, dollars, cents = match.groups()
        chunk_start = matches[index - 1].start() if index else 0
        image_match = NEWEGG_IMAGE_PATTERN.search(html[chunk_start : match.start()])
        deals.append(
            RawDeal(
                source="Newegg",
                # Newegg's tracking query string carries the search-result rank
                # position, which shifts between polls even when the product
                # hasn't changed; the canonical /p/<SKU> path is the stable
                # half, so it becomes the id while the url keeps the full link.
                id=re.sub(r"\?.*$", "", url),
                title=_html_unescape(f"{label}{title}".strip()),
                price=_number(f"{dollars.replace(',', '')}.{cents}"),
                url=url,
                image=image_match.group(1) if image_match else None,
            )
        )
    return deals


MICROCENTER_CARD_PATTERN = re.compile(
    r'id="hypProductH2_\d+"[^>]*data-id="(\d+)"[^>]*data-price="([\d.]+)"'
    r'[^>]*data-name="([^"]*)"[^>]*href="([^"]*)"'
)
MICROCENTER_IMAGE_PATTERN = re.compile(
    r'<img id="imgProduct_\d+" class="SearchResultProductImage"[^>]*src="([^"]*)"'
)


def parse_microcenter_html(html: str) -> list[RawDeal]:
    """Parse a Micro Center search-results page.

    Every card is chunked off the SAME match list used for field extraction, so
    a card skipped by the strict pattern can never desync the boundaries. The
    image is the last thumbnail in the chunk: the one directly before this
    card's own anchor, past any skipped neighbour's orphaned thumbnail.
    """
    html = html or ""
    matches = list(MICROCENTER_CARD_PATTERN.finditer(html))
    deals = []
    for index, match in enumerate(matches):
        product_id, price, raw_title, raw_url = match.groups()
        chunk_start = matches[index - 1].start() if index else 0
        images = MICROCENTER_IMAGE_PATTERN.findall(html[chunk_start : match.start()])
        # data-name is entity-encoded, and browser-saved pages double-encode it
        # (a literal inch mark arrives as `&amp;quot;`), so decode twice.
        title = _html_unescape(_html_unescape(raw_title))
        url = raw_url if re.match(r"^https?://", raw_url) else f"https://www.microcenter.com{raw_url}"
        deals.append(
            RawDeal(
                source="MicroCenter",
                id=product_id,
                title=title,
                price=_number(price),
                url=url,
                image=images[-1] if images else None,
            )
        )
    return deals


BESTBUY_CARD_PATTERN = re.compile(
    r'product-list-item-link" href="([^"]+)"[^>]*><h3 class="product-title\s*"\s*title="([^"]+)"'
)
BESTBUY_PRICE_PATTERN = re.compile(
    r'data-testid="price-block-customer-price"[^>]*><span[^>]*class="[^"]*sr-only[^"]*">\$([\d,]+\.\d{2})</span>'
)
BESTBUY_IMAGE_PATTERN = re.compile(r'<img[^>]*data-testid="product-image"[^>]*\ssrc="([^"]*)"')


def parse_bestbuy_html(html: str) -> list[RawDeal]:
    """Parse a Best Buy search-results page (rendered DOM).

    Cards are chunked on their own anchor boundaries rather than a fixed
    lookahead window: a color-swatch carousel between a card's title and its
    price block pushes the gap past 5000 characters, which a window silently
    missed.
    """
    html = html or ""
    matches = list(BESTBUY_CARD_PATTERN.finditer(html))
    deals = []
    for index, match in enumerate(matches):
        chunk_end = matches[index + 1].start() if index + 1 < len(matches) else len(html)
        chunk = html[match.start() : chunk_end]
        price_match = BESTBUY_PRICE_PATTERN.search(chunk)
        if not price_match:
            # No parseable price in this card (e.g. out of stock): skip rather
            # than pair it with a neighbour's price.
            continue
        url, title = match.groups()
        image_match = BESTBUY_IMAGE_PATTERN.search(chunk)
        # Best Buy's canonical per-product code is the URL's last path segment,
        # minus an optional trailing "/sku/<numeric>".
        product_id = re.sub(r"/sku/\d+$", "", url).rstrip("/").split("/")[-1]
        deals.append(
            RawDeal(
                source="BestBuy",
                id=product_id,
                title=_html_unescape(title),
                price=_number(price_match.group(1)),
                url=url,
                image=image_match.group(1) if image_match else None,
            )
        )
    return deals


AMAZON_CARD_PATTERN = re.compile(r'data-asin="([^"]*)"[^>]*data-component-type="s-search-result"')
AMAZON_TITLE_PATTERN = re.compile(r'<h2[^>]*aria-label="([^"]+)"')
AMAZON_PRICE_PATTERN = re.compile(r'a-offscreen">\$([\d,]+\.\d{2})<')
AMAZON_IMAGE_PATTERN = re.compile(r'<img class="s-image"[^>]*\ssrc="([^"]*)"')


def parse_amazon_html(html: str) -> list[RawDeal]:
    """Parse an Amazon search-results page (rendered DOM)."""
    html = html or ""
    matches = list(AMAZON_CARD_PATTERN.finditer(html))
    deals = []
    for index, match in enumerate(matches):
        asin = match.group(1)
        if not asin:
            continue
        chunk_end = matches[index + 1].start() if index + 1 < len(matches) else len(html)
        chunk = html[match.start() : chunk_end]
        title_match = AMAZON_TITLE_PATTERN.search(chunk)
        price_match = AMAZON_PRICE_PATTERN.search(chunk)
        if not title_match or not price_match:
            continue
        image_match = AMAZON_IMAGE_PATTERN.search(chunk)
        deals.append(
            RawDeal(
                source="Amazon",
                id=asin,
                title=_html_unescape(title_match.group(1)),
                price=_number(price_match.group(1)),
                # The canonical /dp/<ASIN> form sidesteps the tracking and
                # ranking query params Amazon's own result hrefs carry.
                url=f"https://www.amazon.com/dp/{asin}",
                image=image_match.group(1) if image_match else None,
            )
        )
    return deals


EBAY_CARD_BOUNDARY = re.compile(r'class="s-card s-card--horizontal"')
EBAY_TITLE_PATTERN = re.compile(r's-card__title"[\s\S]*?class="su-styled-text primary default">([^<]+)</span>')
EBAY_ITEM_PATTERN = re.compile(r'href="https://www\.ebay\.com/itm/(\d+)[^"]*"')
EBAY_PRICE_PATTERN = re.compile(r's-card__price">\$([\d,]+\.\d{2})')
EBAY_SHIPPING_PATTERN = re.compile(r"\+\$([\d,]+\.\d{2})\s*delivery")
EBAY_IMAGE_PATTERN = re.compile(r's-card__image"[^>]*src="([^"]*)"')
EBAY_SUBTITLE_PATTERN = re.compile(r's-card__subtitle-row"[\s\S]{0,400}?</div></div>')
EBAY_FEEDBACK_PATTERN = re.compile(r"(\d+(?:\.\d+)?)%\s*positive\s*\(([\d,]+(?:\.\d+)?)(K)?\)")

# eBay is peer-to-peer, so a bad-actor seller is a real risk this project does
# not otherwise screen for. Both floors must clear: a brand-new seller with
# 2/2 positive reviews shows 100%, but that number means nothing yet.
MIN_SELLER_PERCENT = 98.0
MIN_SELLER_REVIEWS = 50.0


def parse_ebay_html(html: str) -> list[RawDeal]:
    """Parse an eBay search-results page (rendered DOM).

    Layer 1 of the two-layer for-parts filter lives here: both the title and
    eBay's own visible condition text are scanned. The seller-reputation gate
    runs here too, and fails closed - a card with no feedback block at all is
    rejected rather than shown.
    """
    html = html or ""
    boundaries = list(EBAY_CARD_BOUNDARY.finditer(html))
    deals = []
    for index, boundary in enumerate(boundaries):
        chunk_end = boundaries[index + 1].start() if index + 1 < len(boundaries) else len(html)
        chunk = html[boundary.start() : chunk_end]

        title_match = EBAY_TITLE_PATTERN.search(chunk)
        if not title_match:
            continue
        title = _html_unescape(title_match.group(1).strip())
        # Sponsored filler cards ("Shop on eBay", linking at a generic category
        # rather than a real listing) appear in every search.
        if title == "Shop on eBay":
            continue

        item_match = EBAY_ITEM_PATTERN.search(chunk)
        if not item_match:
            continue
        item_id = item_match.group(1)

        price_match = EBAY_PRICE_PATTERN.search(chunk)
        item_price = _number(price_match.group(1)) if price_match else None
        # Sellers set shipping independently of the item price, and the price
        # ceiling and record-low tracking need what would actually be paid.
        shipping_match = EBAY_SHIPPING_PATTERN.search(chunk)
        shipping_cost = (_number(shipping_match.group(1)) if shipping_match else None) or 0.0
        price = round(item_price + shipping_cost, 2) if item_price is not None else None

        subtitle_match = EBAY_SUBTITLE_PATTERN.search(chunk)
        condition_text = _strip_tags(subtitle_match.group(0)) if subtitle_match else ""
        if is_for_parts_listing(title) or is_for_parts_listing(condition_text):
            continue

        feedback_match = EBAY_FEEDBACK_PATTERN.search(chunk)
        if not feedback_match:
            continue
        percent = float(feedback_match.group(1))
        reviews = float(feedback_match.group(2).replace(",", ""))
        if feedback_match.group(3) == "K":
            reviews *= 1000
        if percent < MIN_SELLER_PERCENT or reviews < MIN_SELLER_REVIEWS:
            continue

        image_match = EBAY_IMAGE_PATTERN.search(chunk)
        deals.append(
            RawDeal(
                source="eBay",
                id=item_id,
                title=title,
                price=price,
                url=f"https://www.ebay.com/itm/{item_id}",
                image=image_match.group(1) if image_match else None,
            )
        )
    return deals


# --- Adapters ---------------------------------------------------------------


class RedditSource:
    """Reddit's new-post JSON feed for one subreddit. No credentials needed."""

    def __init__(
        self,
        name="Reddit",
        subreddit=DEFAULT_REDDIT_SUBREDDIT,
        limit=50,
        timeout=30,
        user_agent=DEFAULT_REDDIT_USER_AGENT,
        fetch=fetch_json,
    ):
        self.name = name
        self.subreddit = subreddit
        self.limit = limit
        self.timeout = timeout
        self.user_agent = user_agent
        self._fetch = fetch

    def fetch(self, query=None) -> list[RawDeal]:
        url = f"https://www.reddit.com/r/{self.subreddit}/new.json?limit={self.limit}"
        payload = self._fetch(url, self.timeout, {"User-Agent": self.user_agent})
        return parse_reddit_payload(payload)


class SlickdealsSource:
    """Slickdeals Hot Deals RSS (forum id 9). No credentials needed."""

    URL = "https://slickdeals.net/newsearch.php?rss=1&forumchoice%5B%5D=9"

    def __init__(self, name="Slickdeals", timeout=30, fetch=_default_fetch_text):
        self.name = name
        self.timeout = timeout
        self._fetch = fetch

    def fetch(self, query=None) -> list[RawDeal]:
        return parse_slickdeals_rss(self._fetch(self.URL, self.timeout))


class WootSource:
    """Woot's developer feed. Needs ``sources.options.Woot.apiKey``."""

    def __init__(self, name="Woot", timeout=30, api_key=None, fetch=fetch_json):
        self.name = name
        self.timeout = timeout
        self.api_key = api_key
        self._fetch = fetch

    def fetch(self, query=None) -> list[RawDeal]:
        if not self.api_key:
            raise SourceUnavailable(WOOT_KEY_HINT)
        payload = self._fetch(WOOT_FEED_URL, self.timeout, {"x-api-key": self.api_key})
        return parse_woot_payload(payload)


class BrowserSearchSource:
    """Reusable search adapter for a site that needs a rendered browser page.

    A new browser-backed site only needs a URL template and a pure HTML parser.
    ``browser_options`` maps to ``fetch_rendered_html`` keyword arguments, so a
    slow or heavily scripted site can wait for a selector without changing the
    shared browser plumbing.
    """

    def __init__(
        self,
        name: str,
        url_template: str,
        parser,
        timeout: float = 60,
        fetch_html=fetch_rendered_html,
        browser_options: dict | None = None,
    ):
        self.name = name
        self.url_template = url_template
        self._parser = parser
        self.timeout = timeout
        self._fetch_html = fetch_html
        self.browser_options = dict(browser_options or {})

    def search_url(self, query: str) -> str:
        return self.url_template.format(query=urllib.parse.quote_plus(query))

    def parse(self, html: str) -> list[RawDeal]:
        return self._parser(html)

    def fetch(self, query=None) -> list[RawDeal]:
        if not query or not str(query).strip():
            raise SourceUnavailable(f"{self.name} needs a search query")
        options = {"timeout": self.timeout, **self.browser_options}
        try:
            html = self._fetch_html(self.search_url(str(query)), **options)
        except BrowserError as exc:
            raise SourceUnavailable(str(exc)) from exc
        return self.parse(html)


class NeweggSource:
    """Newegg search results over a plain HTTP GET (no browser needed)."""

    def __init__(self, name="Newegg", timeout=30, fetch=_default_fetch_text):
        self.name = name
        self.timeout = timeout
        self._fetch = fetch

    def search_url(self, query: str) -> str:
        return f"https://www.newegg.com/p/pl?d={urllib.parse.quote_plus(query)}"

    def fetch(self, query=None) -> list[RawDeal]:
        if not query or not str(query).strip():
            raise SourceUnavailable(f"{self.name} needs a search query")
        return parse_newegg_html(self._fetch(self.search_url(str(query)), self.timeout))


class MicroCenterSource(BrowserSearchSource):
    def __init__(self, name="MicroCenter", timeout=60, fetch_html=fetch_rendered_html, browser_options=None):
        super().__init__(
            name,
            "https://www.microcenter.com/search/search_results.aspx?Ntt={query}",
            parse_microcenter_html,
            timeout,
            fetch_html,
            browser_options,
        )


class BestBuySource(BrowserSearchSource):
    def __init__(self, name="BestBuy", timeout=60, fetch_html=fetch_rendered_html, browser_options=None):
        super().__init__(
            name,
            "https://www.bestbuy.com/site/searchpage.jsp?st={query}",
            parse_bestbuy_html,
            timeout,
            fetch_html,
            browser_options,
        )


class AmazonSource(BrowserSearchSource):
    def __init__(self, name="Amazon", timeout=60, fetch_html=fetch_rendered_html, browser_options=None):
        super().__init__(
            name,
            "https://www.amazon.com/s?k={query}",
            parse_amazon_html,
            timeout,
            fetch_html,
            browser_options,
        )


class EbaySource(BrowserSearchSource):
    """eBay search results, Buy-It-Now only, US location."""

    def __init__(self, name="eBay", timeout=60, fetch_html=fetch_rendered_html, browser_options=None):
        # LH_BIN=1 (Buy It Now) and LH_PrefLoc=1 (US item location).
        super().__init__(
            name,
            "https://www.ebay.com/sch/i.html?_nkw={query}&_sacat=0&LH_BIN=1&LH_PrefLoc=1",
            parse_ebay_html,
            timeout,
            fetch_html,
            browser_options,
        )

    def item_is_for_parts(self, item_id: str) -> bool:
        """Layer 2 of the for-parts filter: scan the seller's own description.

        eBay's description lives in an iframe whose ``src`` is a standalone,
        directly-fetchable page, so no parent-page load or iframe extraction is
        needed. Fails closed: any fetch failure counts as for-parts, because a
        missed deal is the accepted failure mode here rather than a broken item
        slipping through on a transient error.
        """
        try:
            html = self._fetch_html(EBAY_DESCRIPTION_URL.format(item_id=item_id), timeout=self.timeout)
        except Exception:  # noqa: BLE001 - fail closed on any description failure
            return True
        if not html or not html.strip():
            return True
        return is_for_parts_listing(_strip_tags(html))


# --- Fixtures and unavailable sources ---------------------------------------


class FixtureSource:
    """Canned deals for offline runs, optionally scoped to one source and query."""

    def __init__(self, items: list[RawDeal], source_name=None):
        self.items = items
        self.source_name = source_name

    def fetch(self, query=None) -> list[RawDeal]:
        return [
            item
            for item in self.items
            if (self.source_name is None or item.source == self.source_name)
            and (item.query is None or item.query == query)
        ]


class UnavailableSource:
    """A configured source this build cannot fetch."""

    def __init__(self, name: str, adapter: str, reason: str | None = None):
        self.name = name
        self.adapter = adapter
        self.reason = reason or (
            f"unknown adapter {adapter!r} for source {name}; check sources.feeds/retailers in config.json"
        )

    def fetch(self, query=None) -> list[RawDeal]:
        raise SourceUnavailable(self.reason)


def load_fixture(path) -> list[RawDeal]:
    """Read a JSON list (or ``{"deals": [...]}``) of raw deals."""
    with open(path, encoding="utf-8-sig") as handle:
        data = json.load(handle)
    if isinstance(data, dict):
        data = data.get("deals") or []
    if not isinstance(data, list):
        raise SourceUnavailable(f"fixture {path} must be a JSON list of deals")
    for index, entry in enumerate(data):
        if not isinstance(entry, dict):
            raise SourceUnavailable(
                f"fixture {path} entry {index} must be a JSON object of deal fields, got {type(entry).__name__}"
            )
    return [RawDeal.from_mapping(entry) for entry in data]


class SourceHub:
    """Adapters keyed by the config ``adapter`` id that selects them."""

    def __init__(self):
        self._by_adapter: dict[str, object] = {}
        self._by_name: dict[str, object] = {}

    def register(self, adapter: str, source) -> None:
        self._by_adapter[adapter] = source
        self._by_name[getattr(source, "name", adapter)] = source

    def for_adapter(self, adapter: str):
        # A missing mapping means config names a source this build doesn't know.
        return self._by_adapter.get(adapter) or UnavailableSource(adapter, adapter)

    def for_source_name(self, name: str):
        return self._by_name.get(name)


def build_source_hub(config, fixture_path=None) -> SourceHub:
    """Build every configured source adapter, or fixtures when asked for an offline run."""
    hub = SourceHub()
    sources = config.get("sources") or {}
    options = sources.get("options") or {}
    runtime = config.get("runtime") or {}
    timeout = runtime.get("sourceTimeoutSec") or 30
    browser_defaults = runtime.get("browser") or {}

    fixture_items = load_fixture(fixture_path) if fixture_path else None

    for key in ("feeds", "retailers"):
        for entry in sources.get(key) or []:
            name = entry["name"]
            adapter = entry.get("adapter") or ""
            if fixture_items is not None:
                hub.register(adapter, FixtureSource(fixture_items, source_name=name))
            else:
                hub.register(adapter, _build_live_adapter(name, adapter, options, timeout, browser_defaults))
    return hub


_BROWSER_ADAPTERS = {
    "microcenter": MicroCenterSource,
    "bestbuy": BestBuySource,
    "amazon": AmazonSource,
    "ebay": EbaySource,
}


def _browser_options(source_options: dict, defaults=None) -> dict:
    """Translate readable config keys to the system-browser arguments."""
    browser = dict(defaults) if isinstance(defaults, dict) else {}
    overrides = source_options.get("browser") or {}
    if isinstance(overrides, dict):
        browser.update(overrides)
    options = {}
    wait_ms = browser.get("waitMs")
    if isinstance(wait_ms, (int, float)) and not isinstance(wait_ms, bool):
        options["wait_ms"] = max(0, int(wait_ms))
    for config_key, argument in (
        ("name", "browser"),
        ("waitFor", "wait_for"),
        ("userAgent", "user_agent"),
        ("userDataDir", "user_data_dir"),
        ("debuggerAddress", "debugger_address"),
    ):
        value = browser.get(config_key)
        if isinstance(value, str) and value.strip():
            options[argument] = value
    if isinstance(browser.get("headless"), bool):
        options["headless"] = browser["headless"]
    return options


def _build_live_adapter(name: str, adapter: str, options: dict, timeout: float, browser_defaults=None):
    source_options = options.get(name) or {}
    if adapter == "reddit":
        return RedditSource(
            name=name,
            subreddit=source_options.get("subreddit") or DEFAULT_REDDIT_SUBREDDIT,
            limit=source_options.get("limit") or 50,
            timeout=timeout,
            user_agent=source_options.get("userAgent") or DEFAULT_REDDIT_USER_AGENT,
        )
    if adapter == "slickdeals":
        return SlickdealsSource(name=name, timeout=timeout)
    if adapter == "woot":
        return WootSource(name=name, timeout=timeout, api_key=source_options.get("apiKey"))
    if adapter == "newegg":
        return NeweggSource(name=name, timeout=timeout)
    browser_adapter = _BROWSER_ADAPTERS.get(adapter)
    if browser_adapter:
        return browser_adapter(
            name=name,
            timeout=timeout,
            browser_options=_browser_options(source_options, browser_defaults),
        )
    return UnavailableSource(name, adapter)
