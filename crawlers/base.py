"""Shared data schema, normalization helpers, and parallel base crawler."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field, fields
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from lxml import html as lxml_html

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

KNOWN_MAKES = (
    "Mercedes-Maybach",
    "Mercedes Maybach",
    "Mercedes-Benz",
    "Mercedes Benz",
    "Mercedes-AMG",
    "Mercedes AMG",
    "Maruti Suzuki",
    "Morris Garages",
    "Morris Garage",
    "Land Rover",
    "Range Rover",
    "Landrover",
    "Aston Martin",
    "Rolls-Royce",
    "Rolls Royce",
    "Force Motors",
    "Volkswagen",
    "Mitsubishi",
    "Lamborghini",
    "Chevrolet",
    "Mahindra",
    "Maserati",
    "Bentley",
    "Ferrari",
    "Hyundai",
    "Porsche",
    "Toyota",
    "Honda",
    "Skoda",
    "Renault",
    "Nissan",
    "Jaguar",
    "Citroen",
    "Datsun",
    "Suzuki",
    "Volvo",
    "Lexus",
    "Isuzu",
    "Tata",
    "Ford",
    "Jeep",
    "Audi",
    "Mini",
    "Kia",
    "BMW",
    "GMC",
    "MG",
    "BYD",
    "Mercedes",
)

_TITLE_NOISE_PREFIX_RE = re.compile(
    r"^(?:(?:199\d|20[0-3]\d)\s+|(?:january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+|(?:used|pre-owned|certified)\s+|\d{5,6}\s+)+",
    re.I,
)

NON_CAR_MAKES = frozenset({
    "ducati",
    "triumph",
    "indian",
    "harley",
    "harley-davidson",
    "kawasaki",
    "yamaha",
    "royal enfield",
    "bajaj",
    "ktm",
    "aprilia",
    "bmw motorrad",
    "hero",
    "tvs",
})

NON_CAR_BODY_TOKENS = (
    "motorcycle",
    "motorbike",
    "superbike",
    "sports bike",
    "sport bike",
    "cruiser",
    "crusier",
    "scooter",
    "modified bus",
    "caravan",
)

NON_CAR_TITLE_RE = re.compile(
    r"\b(?:panigale|street\s*fighter|rocket\s*3|scout\s*sixty|chief\s*classic|traveller|eicher|motorrad)\b",
    re.I,
)


def is_non_car_vehicle(
    title: str | None,
    make: str | None = None,
    body_type: str | None = None,
) -> bool:
    """Return True for motorcycles, buses, trucks, and commercial caravans."""
    mk = (make or "").strip().lower()
    if mk in NON_CAR_MAKES:
        return True
    bt = (body_type or "").strip().lower()
    if any(tok in bt for tok in NON_CAR_BODY_TOKENS):
        return True
    t = title or ""
    if NON_CAR_TITLE_RE.search(t):
        return True
    if t:
        first_word = clean_text(re.sub(r"^(?:199\d|20[0-3]\d)\s+", "", t)).split(" ")[0].lower()
        if first_word in NON_CAR_MAKES:
            return True
    return False

CARD_HASH_FIELDS = (
    "source",
    "segment",
    "listing_id",
    "url",
    "title",
    "price_inr",
    "price_raw",
    "emi_inr",
    "year",
    "kms",
    "fuel_type",
    "transmission",
    "location",
    "status",
    "image_url",
)


_VOLATILE_IMG_PARAMS = frozenset(
    {"v", "t", "ts", "_", "cb", "cache", "signature", "expires", "x-amz-signature", "x-amz-date"}
)


def _stable_image_url(url: str | None) -> str | None:
    if not url or "?" not in url:
        return url
    parts = urlsplit(url)
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() not in _VOLATILE_IMG_PARAMS]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept), ""))


@dataclass
class CarListing:
    """Canonical used-car listing schema shared across all dealer modules."""

    source: str
    segment: str
    listing_id: str
    url: str
    title: str
    price_inr: int | None
    price_raw: str | None
    year: int | None
    kms: int | None
    fuel_type: str | None
    make: str | None = None
    model: str | None = None
    make_month_year: str | None = None
    transmission: str | None = None
    body_type: str | None = None
    ownership: str | None = None
    owner_number: int | None = None
    color: str | None = None
    rto: str | None = None
    registration_number: str | None = None
    registration_type: str | None = None
    insurance_type: str | None = None
    insurance_validity: str | None = None
    market_price_inr: int | None = None
    savings_inr: int | None = None
    emi_inr: int | None = None
    status: str = "Available"
    is_certified: bool = False
    location: str | None = None
    brand_id: str | None = None
    shortlisted_count: int | None = None
    dealer_last_updated: str | None = None
    description: str | None = None
    warranty: str | None = None
    modifications: str | None = None
    video_url: str | None = None
    contact_phone: str | None = None
    whatsapp_url: str | None = None
    image_url: str | None = None
    gallery_images: list[str] = field(default_factory=list)
    benefits: list[str] = field(default_factory=list)
    features: dict[str, str] = field(default_factory=dict)
    specs: dict[str, str] = field(default_factory=dict)
    raw_card: dict[str, Any] = field(default_factory=dict)

    def card_signature(self) -> str:
        """Deterministic SHA-256 hash of card-level summary attributes."""
        payload = {k: (_stable_image_url(getattr(self, k)) if k == "image_url" else getattr(self, k)) for k in CARD_HASH_FIELDS}
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def full_signature(self) -> str:
        """Deterministic SHA-256 hash of all extracted vehicle attributes."""
        payload = {f.name: getattr(self, f.name) for f in fields(self)}
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


def clean_text(value: str | None) -> str:
    """Collapse internal whitespace and strip leading/trailing spaces."""
    if not value:
        return ""
    return re.sub(r"\s+", " ", value).strip()


def xpath_class(cls_name: str) -> str:
    """Build an XPath predicate matching an exact CSS class token."""
    return f'contains(concat(" ", normalize-space(@class), " "), " {cls_name} ")'


def first_text(node: lxml_html.HtmlElement, xpath_expr: str) -> str:
    """Return cleaned text for the first XPath match, or an empty string."""
    matches = node.xpath(xpath_expr)
    if not matches:
        return ""
    first = matches[0]
    if isinstance(first, str):
        return clean_text(first)
    return clean_text(" ".join(first.xpath(".//text()")))


def parse_int(value: str | None) -> int | None:
    """Extract the first integer from a string after stripping commas."""
    text = clean_text(value).replace(",", "")
    match = re.search(r"\d+", text)
    return int(match.group(0)) if match else None


def parse_price_inr(value: str | None) -> int | None:
    """Normalize INR strings including digits, commas, Lakhs, Crores, and compound terms.

    Examples:
        "1390000" -> 1390000
        "₹8,25,000" -> 825000
        "₹ 9.90 L" -> 990000
        "₹65 Lakhs 75 thousand" -> 6575000
        "₹1 Crore 19 Lakhs" -> 11900000
        "BOOKED" / "Sold" -> None
    """
    text = clean_text(value)
    if not text:
        return None

    unit_matches = re.findall(
        r"([\d,]+(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?|l|thousands?|k)\b",
        text,
        flags=re.I,
    )
    if unit_matches:
        total = 0.0
        for num_str, unit in unit_matches:
            num = float(num_str.replace(",", ""))
            u = unit.lower()
            if u.startswith("c"):
                total += num * 10_000_000
            elif u.startswith("l"):
                total += num * 100_000
            else:
                total += num * 1_000
        return round(total) if total > 0 else None

    digits = re.sub(r"[^\d]", "", text)
    return int(digits) if digits else None


def parse_year_from_text(value: str | None) -> int | None:
    """Extract a plausible 4-digit model year (1990 to current+1)."""
    if not value:
        return None
    from datetime import datetime

    max_year = datetime.now().year + 1
    matches = [int(y) for y in re.findall(r"\b(199\d|20[0-3]\d)\b", value) if 1990 <= int(y) <= max_year]
    return matches[0] if matches else None


def parse_owner_number(value: str | None) -> int | None:
    """Normalize ownership text ('1st', 'First', '2 nd Owner') to an integer."""
    if not value:
        return None
    digit = parse_int(value)
    if digit is not None and 1 <= digit <= 10:
        return digit
    words = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}
    low = clean_text(value).lower()
    for word, num in words.items():
        if word in low:
            return num
    return None


_INDIAN_PLATE_RE = re.compile(
    r"^(?:[A-Z]{2}\d{1,2}[A-Z]{1,3}\d{3,4}|\d{2}BH\d{4}[A-Z]{1,2})$"
)


def normalize_registration_number(value: str | None) -> str | None:
    """Return a canonical unmasked Indian registration plate, or None if masked/partial/placeholder."""
    if not value:
        return None
    raw = value.strip().upper()
    if "*" in raw or "XXX" in raw:
        return None
    cleaned = re.sub(r"[^A-Z0-9]", "", raw)
    if len(cleaned) < 8 or len(cleaned) > 11:
        return None
    if cleaned in {"NOTPROVIDED", "UNREGISTERED", "NEWVEHICLE", "APPLIEDFOR"}:
        return None
    if not _INDIAN_PLATE_RE.match(cleaned):
        return None
    # Reject placeholder / masked patterns (e.g. XX00XX0000, MH00XX0000, UP32XX0000, KA00MM0000, NA001001)
    if cleaned.startswith(("XX", "NA", "00")):
        return None
    if re.match(r"^[A-Z]{2}00", cleaned) or re.search(r"0{3,4}$", cleaned):
        return None
    return cleaned


def infer_make_model(title: str) -> tuple[str | None, str | None]:
    """Best-effort make and model extraction from a vehicle title."""
    cleaned = clean_text(title)
    if not cleaned:
        return None, None
    # Strip leading years, month names, "Used", or stray odometer prefixes (e.g. "2019 October Mercedes", "76000 BMW X7")
    cleaned = _TITLE_NOISE_PREFIX_RE.sub("", cleaned).strip()
    cleaned = re.sub(r"\bMercedes-\s+Benz\b", "Mercedes-Benz", cleaned, flags=re.I)
    if not cleaned:
        return None, None
    low = cleaned.lower()
    canonical_map = {
        "mercedes": "Mercedes-Benz",
        "mercedes benz": "Mercedes-Benz",
        "mercedes amg": "Mercedes-Benz",
        "mercedes-amg": "Mercedes-Benz",
        "mercedes maybach": "Mercedes-Benz",
        "mercedes-maybach": "Mercedes-Benz",
        "landrover": "Land Rover",
        "rolls royce": "Rolls-Royce",
        "morris garage": "MG Motors",
        "morris garages": "MG Motors",
    }
    for make in KNOWN_MAKES:
        if low.startswith(make.lower() + " "):
            remainder = clean_text(cleaned[len(make) :])
            remainder = re.sub(r"\s+\b(199\d|20[0-3]\d)\b$", "", remainder).strip()
            model = remainder.split(" ")[0] if remainder else None
            canonical_make = canonical_map.get(make.lower(), make)
            return canonical_make, model
    parts = cleaned.split(" ")
    if len(parts) >= 2:
        return parts[0], parts[1]
    return parts[0], None


def dedupe_preserve_order(items: list[str]) -> list[str]:
    """Return unique non-empty strings while preserving original order."""
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        cleaned = clean_text(item)
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return out


class BaseDealerScraper(ABC):
    """Template-method base scraper with thread-safe throttling and parallel detail enrichment."""

    source_name: str
    dealer_name: str
    city_region: str
    dealer_type: str = "local"
    base_url: str
    default_delay: float = 0.25
    detail_workers: int = 6
    requires_detail_fetch: bool = True
    rate_limit_group: str | None = None

    _group_registry_lock = threading.Lock()
    _group_state: dict[str, tuple[threading.Lock, list[float]]] = {}

    def __init__(
        self,
        delay: float | None = None,
        timeout: float = 25.0,
        stop_event: threading.Event | None = None,
    ) -> None:
        self.delay = self.default_delay if delay is None else delay
        self.stop_event = stop_event or threading.Event()
        self.log = logging.getLogger(f"crawlers.{getattr(self, 'source_name', 'base')}")
        self.client = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
            limits=httpx.Limits(
                max_connections=max(16, self.detail_workers + 12),
                max_keepalive_connections=max(10, self.detail_workers + 4),
            ),
        )
        if self.rate_limit_group:
            with BaseDealerScraper._group_registry_lock:
                if self.rate_limit_group not in BaseDealerScraper._group_state:
                    BaseDealerScraper._group_state[self.rate_limit_group] = (threading.Lock(), [0.0])
                self._lock, self._next_allowed_ref = BaseDealerScraper._group_state[self.rate_limit_group]
        else:
            self._lock = threading.Lock()
            self._next_allowed_ref = [0.0]
        self._last_cooldown_log_at = 0.0
        self._last_adaptive_bump_at = 0.0

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self.client.close()

    def _acquire_rate_slot(self) -> None:
        if self.stop_event.is_set():
            raise InterruptedError("Shutdown requested")
        if self.delay <= 0:
            return
        wait_for = 0.0
        with self._lock:
            now = time.monotonic()
            next_at = self._next_allowed_ref[0]
            if now < next_at:
                wait_for = next_at - now
                self._next_allowed_ref[0] = next_at + self.delay
            else:
                self._next_allowed_ref[0] = now + self.delay
        if wait_for > 0:
            if self.stop_event.wait(wait_for):
                raise InterruptedError("Shutdown requested")

    def _push_rate_cooldown(self, cooldown_seconds: float, *, status_code: int | None = None) -> None:
        with self._lock:
            now = time.monotonic()
            target = now + cooldown_seconds
            if target > self._next_allowed_ref[0]:
                self._next_allowed_ref[0] = target
            if status_code in (403, 429) and now >= self._last_adaptive_bump_at + 10.0:
                self.delay = min(0.25, max(self.delay * 1.5, 0.035))
                self._last_adaptive_bump_at = now
            if now >= self._last_cooldown_log_at + 15.0:
                self._last_cooldown_log_at = now
                self.log.warning(
                    "HTTP %s rate-limit/block; cooling down %.0fs (delay=%.3fs)",
                    status_code or "error",
                    cooldown_seconds,
                    self.delay,
                )

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Send an HTTP request with thread-safe rate limiting and transient retries."""
        last_exc: Exception | None = None
        for attempt in range(4):
            if self.stop_event.is_set():
                raise InterruptedError("Shutdown requested")
            self._acquire_rate_slot()
            try:
                resp = self.client.request(method, url, **kwargs)
                resp.raise_for_status()
                return resp
            except httpx.TooManyRedirects:
                raise
            except (httpx.HTTPError, httpx.TimeoutException) as exc:
                last_exc = exc
                status_code: int | None = None
                if isinstance(exc, httpx.HTTPStatusError):
                    status_code = exc.response.status_code
                    # Don't waste retries on permanent client errors (except rate limits/blocks/timeouts)
                    if 400 <= status_code < 500 and status_code not in (403, 408, 429):
                        raise
                if attempt < 3:
                    backoff = 1.5 * (attempt + 1)
                    if status_code in (403, 429, 503):
                        backoff = (45.0 if status_code == 403 else 15.0) * (attempt + 1)
                        self._push_rate_cooldown(backoff, status_code=status_code)
                    if self.stop_event.wait(backoff):
                        raise InterruptedError("Shutdown requested") from exc
        assert last_exc is not None
        raise last_exc

    @abstractmethod
    def iter_listing_pages(self) -> list[CarListing]:
        """Crawl all paginated listing endpoints and return deduplicated cards."""

    @abstractmethod
    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        """Populate listing with full detail-page specs, pricing, and media."""

    def enrich_listing(self, listing: CarListing) -> CarListing:
        """Fetch and parse the canonical detail page for a single listing."""
        if not self.requires_detail_fetch:
            return listing
        resp = self.request("GET", listing.url)
        self.parse_detail_page(listing, resp.text)
        return listing

    def enrich_many(
        self,
        listings: list[CarListing],
        max_workers: int | None = None,
        on_item_done: Callable[[CarListing], None] | None = None,
    ) -> tuple[int, dict[str, str]]:
        """Enrich multiple listings concurrently; returns (success_count, {listing_id: error})."""
        if not listings or not self.requires_detail_fetch:
            return len(listings), {}

        workers = max(1, max_workers or self.detail_workers)
        if workers == 1 or len(listings) == 1:
            ok = 0
            errors: dict[str, str] = {}
            for item in listings:
                if self.stop_event.is_set():
                    break
                try:
                    self.enrich_listing(item)
                    ok += 1
                    if on_item_done is not None:
                        on_item_done(item)
                except InterruptedError:
                    break
                except Exception as exc:
                    errors[item.listing_id] = f"{type(exc).__name__}: {exc}"
            return ok, errors

        ok = 0
        errors = {}
        max_in_flight = max(workers * 4, workers)
        it = iter(listings)
        pending: dict[Any, CarListing] = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            def _fill() -> None:
                while len(pending) < max_in_flight and not self.stop_event.is_set():
                    try:
                        item = next(it)
                    except StopIteration:
                        break
                    pending[pool.submit(self.enrich_listing, item)] = item

            _fill()
            while pending:
                done, _ = wait(pending.keys(), return_when=FIRST_COMPLETED)
                for fut in done:
                    item = pending.pop(fut)
                    try:
                        fut.result()
                        ok += 1
                        if on_item_done is not None:
                            on_item_done(item)
                    except InterruptedError:
                        pass
                    except Exception as exc:
                        errors[item.listing_id] = f"{type(exc).__name__}: {exc}"
                if self.stop_event.is_set():
                    for fut in pending:
                        fut.cancel()
                    break
                _fill()
        return ok, errors


def run_module_cli(scraper_cls: type[BaseDealerScraper]) -> None:
    """Standalone debug runner for any single crawler module."""
    import argparse

    parser = argparse.ArgumentParser(description=f"Debug crawler module: {scraper_cls.source_name}")
    parser.add_argument("--limit", type=int, default=3, help="Sample detail pages to enrich (0 = all).")
    parser.add_argument("--delay", type=float, default=None, help="Override request delay in seconds.")
    args = parser.parse_args()

    scraper = scraper_cls(delay=args.delay)
    try:
        items = scraper.iter_listing_pages()
        target = items if args.limit == 0 else items[: args.limit]
        ok, errs = scraper.enrich_many(target)
        print(
            json.dumps(
                {
                    "source": scraper.source_name,
                    "dealer": scraper.dealer_name,
                    "region": scraper.city_region,
                    "extracted": len(items),
                    "details_ok": ok,
                    "detail_errors": errs,
                    "sample": [asdict(x) for x in target[:2]],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    finally:
        scraper.close()
