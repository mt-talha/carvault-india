"""Cars24 (Pan-India platform across major Indian hubs) crawler module."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from crawlers.base import (
    BaseDealerScraper,
    CarListing,
    clean_text,
    dedupe_preserve_order,
    parse_int,
    run_module_cli,
)


class Cars24Scraper(BaseDealerScraper):
    """Adapter for Cars24's catalog gateway POST listing API (all attributes inline)."""

    source_name = "cars24"
    dealer_name = "Cars24"
    city_region = "Pan-India (All Cities)"
    dealer_type = "platform"
    base_url = "https://www.cars24.com"
    api_url = "https://car-catalog-gateway-in.c24.tech/listing/v1/buy-used-car"
    default_delay = 0.1
    detail_workers = 1
    requires_detail_fetch = False

    DEFAULT_CITIES: tuple[tuple[str, str], ...] = (
        ("2", "New Delhi"),
        ("5", "Gurgaon"),
        ("134", "Noida"),
        ("2378", "Mumbai"),
        ("4709", "Bangalore"),
        ("3686", "Hyderabad"),
        ("2423", "Pune"),
        ("5732", "Chennai"),
        ("1692", "Ahmedabad"),
        ("777", "Kolkata"),
        ("2130", "Jaipur"),
        ("769", "Chandigarh"),
        ("6356", "Kochi"),
        ("290", "Lucknow"),
        ("2920", "Indore"),
        ("1605", "Surat"),
        ("6105", "Coimbatore"),
    )

    _API_HEADERS = {
        "Content-Type": "application/json",
        "X_TENANT_ID": "INDIA_CAR_LISTING",
        "Origin": "https://www.cars24.com",
        "Referer": "https://www.cars24.com/",
    }

    DEFAULT_CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "cars24_cities_cache.json"
    DEFAULT_CACHE_TTL_S = 7 * 24 * 3600
    MAX_PAGES_PER_CITY = 500

    def __init__(
        self,
        delay: float | None = None,
        timeout: float = 25.0,
        stop_event: threading.Event | None = None,
        cities: tuple[tuple[str, str], ...] | None = None,
        discover_cities: bool = True,
        cities_cache_path: Path | None = None,
        cache_ttl_seconds: float = DEFAULT_CACHE_TTL_S,
    ) -> None:
        super().__init__(delay=delay, timeout=timeout, stop_event=stop_event)
        self._explicit_cities = cities is not None
        self.cities = cities or self.DEFAULT_CITIES
        self.discover_cities = discover_cities and not self._explicit_cities
        self._cities_cache_path = cities_cache_path or self.DEFAULT_CACHE_PATH
        self._cache_ttl_seconds = cache_ttl_seconds

    def _load_cached_cities(self) -> list[tuple[str, str]] | None:
        path = self._cities_cache_path
        if not path or not path.exists():
            return None
        try:
            age = time.time() - path.stat().st_mtime
            if age > self._cache_ttl_seconds:
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
            cities = data.get("cities") if isinstance(data, dict) else None
            if isinstance(cities, list) and cities:
                parsed = [(str(c[0]), str(c[1])) for c in cities if isinstance(c, list | tuple) and len(c) == 2]
                if parsed:
                    self.log.info("Cars24 loaded %d cached cities from %s", len(parsed), path.name)
                    return parsed
        except Exception:
            return None
        return None

    def _save_cached_cities(self, cities: list[tuple[str, str]]) -> None:
        path = self._cities_cache_path
        if not path or not cities:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump({"updated_at": datetime.now(timezone.utc).isoformat(), "cities": cities}, fh)
                os.replace(tmp_name, path)
            except Exception:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
        except Exception:
            pass

    def _discover_pan_india_cities(self) -> list[tuple[str, str]]:
        """Discover all serviceable Cars24 cityIds across India (with local TTL cache)."""
        cached = self._load_cached_cities()
        if cached is not None:
            return cached

        by_id: dict[str, str] = {cid: cname for cid, cname in self.cities}
        try:
            resp = self.request("GET", f"{self.base_url}/buy-used-cars/")
            slugs = sorted(set(re.findall(r"buy-used-cars-([a-z0-9-]+)/", resp.text)))
        except InterruptedError:
            raise
        except Exception as exc:
            self.log.warning("Cars24 city directory fetch failed, using %d defaults: %s", len(by_id), exc)
            return list(by_id.items())

        if not slugs:
            return list(by_id.items())

        known_names = {cname.lower() for cname in by_id.values()}
        target_slugs = [
            s for s in slugs
            if s.replace("-", " ").lower() not in known_names
        ]

        def _resolve_slug(slug: str) -> tuple[str, str] | None:
            if self.stop_event.is_set():
                return None
            try:
                r = self.request("GET", f"{self.base_url}/buy-used-cars-{slug}/")
                m = re.search(r"CC_(\d+)", r.text)
                if not m:
                    return None
                return m.group(1), slug.replace("-", " ").title()
            except InterruptedError:
                return None
            except Exception:
                return None

        if target_slugs:
            with ThreadPoolExecutor(max_workers=8) as pool:
                futs = [pool.submit(_resolve_slug, s) for s in target_slugs]
                for fut in as_completed(futs):
                    res = fut.result()
                    if res and res[0] not in by_id:
                        by_id[res[0]] = res[1]

        resolved = list(by_id.items())
        if len(resolved) > len(self.cities):
            self._save_cached_cities(resolved)
        self.log.info("Cars24 pan-India city list resolved: %d cities", len(resolved))
        return resolved

    @staticmethod
    def _format_epoch(epoch_val: Any) -> str | None:
        if epoch_val in (None, "", 0):
            return None
        try:
            ts = float(epoch_val)
            if ts > 1e12:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        except (TypeError, ValueError, OSError):
            return None

    def _parse_item(self, item: dict[str, Any], city_name: str) -> CarListing:
        lid = str(item["appointmentId"])
        make = clean_text(item.get("make")) or None
        model = clean_text(item.get("model")) or None
        variant = clean_text(item.get("variant"))
        car_name = clean_text(item.get("carName"))
        base_title = car_name or clean_text(f"{make or ''} {model or ''}")
        title = clean_text(f"{base_title} {variant}")

        price = item.get("listingPrice")
        price_inr = round(float(price)) if price is not None else None
        orig_price = item.get("originalPrice")
        market_price_inr = round(float(orig_price)) if orig_price is not None else None
        discount = item.get("discount")
        savings_inr = round(float(discount)) if discount else None

        rel_url = (item.get("cdpRelativeUrl") or f"buy-used-car-{lid}/").lstrip("/")
        url = f"{self.base_url}/{rel_url}"

        raw_status = clean_text(str(item.get("status") or "")).upper()
        biz_tag = clean_text(((item.get("businessTag") or {}).get("label")) or "")
        is_certified = "assured" in biz_tag.lower() or item.get("businessVertical") == "GS"

        if raw_status == "SOLD":
            status = "Sold"
        elif raw_status in ("BOOKED", "RESERVED"):
            status = "Booked"
        elif is_certified:
            status = "Certified"
        else:
            status = "Available"

        trans_obj = item.get("transmissionType")
        transmission = (
            clean_text(trans_obj.get("value") or trans_obj.get("display"))
            if isinstance(trans_obj, dict)
            else clean_text(str(trans_obj or ""))
        ) or None

        odo_obj = item.get("odometer")
        kms = (
            parse_int(str(odo_obj.get("value") or ""))
            if isinstance(odo_obj, dict)
            else parse_int(str(odo_obj or ""))
        )

        owner_num = parse_int(str(item.get("ownership") or ""))
        ownership = f"{owner_num} Owner" if owner_num else None

        emi_obj = item.get("emiDetails") or {}
        emi_val = emi_obj.get("emiStartingValue")
        emi_inr = round(float(emi_val)) if emi_val else None

        img_url = (
            ((item.get("listingImage") or {}).get("uri"))
            or ((item.get("detailImage") or {}).get("uri"))
            or None
        )

        locality = clean_text(((item.get("address") or {}).get("locality")) or "")
        if locality and city_name and city_name.lower() not in locality.lower():
            location: str | None = f"{locality}, {city_name}"
        else:
            location = locality or city_name or None

        raw_features = [clean_text(str(f)) for f in (item.get("features") or []) if clean_text(str(f))]
        features = {f: "Yes" for f in raw_features}

        benefits: list[str] = []
        for b in (item.get("assuranceV2") or {}).get("list") or []:
            txt = clean_text(((b.get("content") or {}).get("text")) or "")
            if txt:
                benefits.append(txt)

        ins_validity = self._format_epoch(item.get("insuranceExpiry"))
        reg_date = self._format_epoch(item.get("registrationDate"))

        specs = {
            k: str(v)
            for k, v in (
                ("Make", make),
                ("Model", model),
                ("Variant", variant or None),
                ("Make Year", item.get("year")),
                ("Registration Date", reg_date),
                ("Fuel Type", item.get("fuelType")),
                ("Transmission", transmission),
                ("Body Type", item.get("bodyType")),
                ("Color", item.get("color")),
                ("RTO", item.get("cityRto")),
                ("Owners", owner_num),
                ("Seats", item.get("seats")),
                ("Fitness Age", item.get("fitnessAge")),
                ("Insurance Validity", ins_validity),
                ("Business Vertical", item.get("businessVertical")),
            )
            if v not in (None, "")
        }

        return CarListing(
            source=self.source_name,
            segment=clean_text(item.get("carSegment") or item.get("businessVertical") or "STANDARD").lower(),
            listing_id=lid,
            url=url,
            title=title,
            make=make,
            model=model,
            year=parse_int(str(item.get("year") or "")),
            kms=kms,
            fuel_type=clean_text(item.get("fuelType")).title() or None,
            transmission=transmission.title() if transmission else None,
            body_type=clean_text(item.get("bodyType")).title() or None,
            owner_number=owner_num,
            ownership=ownership,
            color=clean_text(item.get("color")) or None,
            rto=clean_text(item.get("cityRto")) or None,
            registration_number=clean_text(item.get("maskedRegNum")) or None,
            insurance_validity=ins_validity,
            price_inr=price_inr,
            price_raw=str(price_inr) if price_inr is not None else None,
            market_price_inr=market_price_inr,
            savings_inr=savings_inr,
            emi_inr=emi_inr,
            status=status,
            is_certified=is_certified,
            location=location,
            dealer_last_updated=clean_text(str(item.get("firstListingTime") or "")) or None,
            image_url=img_url,
            gallery_images=[img_url] if img_url else [],
            benefits=dedupe_preserve_order(benefits),
            features=features,
            specs=specs,
            raw_card={
                "cityId": item.get("cityId"),
                "cityCode": item.get("cityCode"),
                "locationCode": item.get("locationCode"),
                "businessVertical": item.get("businessVertical"),
            },
        )

    def iter_listing_pages(self) -> list[CarListing]:
        collected: list[CarListing] = []
        seen_ids: set[str] = set()

        city_list = self._discover_pan_india_cities() if self.discover_cities else list(self.cities)
        for city_id, city_name in city_list:
            if self.stop_event.is_set():
                raise InterruptedError("Shutdown requested")
            search_after: list[Any] = []
            consecutive_dup_pages = 0
            page_count = 0
            while page_count < self.MAX_PAGES_PER_CITY:
                page_count += 1
                if self.stop_event.is_set():
                    raise InterruptedError("Shutdown requested")
                payload = {
                    "searchFilter": [],
                    "cityId": city_id,
                    "sort": "bestmatch",
                    "size": 30,
                    "searchAfter": search_after,
                    "filterVersion": 5,
                }
                resp = self.request("POST", self.api_url, headers=self._API_HEADERS, json=payload)
                data = resp.json()
                results = data.get("content") or []
                if not results:
                    break

                cities_meta = data.get("cities") or {}
                resolved_city = clean_text(((cities_meta.get(city_id) or {}).get("name")) or "") or city_name

                new_in_page = 0
                for item in results:
                    lid = str(item.get("appointmentId") or "")
                    if lid and lid not in seen_ids:
                        seen_ids.add(lid)
                        collected.append(self._parse_item(item, resolved_city))
                        new_in_page += 1

                if new_in_page == 0:
                    consecutive_dup_pages += 1
                else:
                    consecutive_dup_pages = 0

                next_cursor = (data.get("page") or {}).get("searchAfter") or []
                if not next_cursor or next_cursor == search_after or consecutive_dup_pages >= 2:
                    break
                search_after = next_cursor

        return collected

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        pass


Scraper = Cars24Scraper

if __name__ == "__main__":
    run_module_cli(Scraper)
