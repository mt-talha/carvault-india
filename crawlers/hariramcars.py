"""Hariram Motors / Hariram Cars (Surat, Gujarat) crawler module."""

from __future__ import annotations

import re
import threading
from typing import Any

from crawlers.base import (
    BaseDealerScraper,
    CarListing,
    clean_text,
    dedupe_preserve_order,
    infer_make_model,
    parse_int,
    parse_year_from_text,
    run_module_cli,
)


class HariramCarsScraper(BaseDealerScraper):
    """Adapter for Hariram Cars Surat via `/api/cars` JSON endpoint."""

    source_name = "hariramcars"
    dealer_name = "Hariram Motors"
    city_region = "Surat, Gujarat"
    base_url = "https://www.hariramcars.com"
    api_url = "https://www.hariramcars.com/api/cars"
    default_delay = 0.25
    detail_workers = 1
    requires_detail_fetch = False

    def __init__(
        self,
        delay: float | None = None,
        timeout: float = 25.0,
        stop_event: threading.Event | None = None,
    ) -> None:
        super().__init__(delay=delay, timeout=timeout, stop_event=stop_event)

    def _parse_item(self, item: dict[str, Any]) -> CarListing:
        lid = str(item.get("_id") or item.get("slug") or "")
        slug = clean_text(item.get("slug")) or lid
        url = f"{self.base_url}/catalog/{slug}"

        make = clean_text(item.get("make")) or None
        model = clean_text(item.get("model")) or None
        variant = clean_text(item.get("variant"))
        raw_title = clean_text(item.get("title"))
        composed = clean_text(f"{make or ''} {model or ''} {variant}")
        title = composed or raw_title or slug.replace("-", " ").title()
        if not make or not model:
            inf_make, inf_model = infer_make_model(title)
            make = make or inf_make
            model = model or inf_model

        year = parse_int(str(item.get("year") or "")) or parse_year_from_text(raw_title)
        kms = parse_int(str(item.get("kms") or ""))
        price_val = item.get("price")
        price_inr = round(float(price_val)) if price_val not in (None, "", 0) else None

        owners_num = parse_int(str(item.get("owners") or ""))
        ownership = f"{owners_num} Owner" if owners_num else None

        reg_code = clean_text(item.get("registration")) or None
        desc = item.get("description") or None
        reg_number: str | None = None
        if desc:
            m_reg = re.search(r"Reg\.?\s*No\.?\s*[-:*]+\s*([A-Z]{2}[-\s]?\d{1,2}[-\s]?[A-Z]{1,3}[-\s]?\d{3,4})", desc, re.I)
            if m_reg:
                reg_number = clean_text(m_reg.group(1)).upper()

        raw_status = clean_text(str(item.get("status") or "")).lower()
        if "sold" in raw_status:
            status = "Sold"
        elif "book" in raw_status:
            status = "Booked"
        else:
            status = "Available"

        images = [
            clean_text(img.get("url"))
            for img in (item.get("images") or [])
            if isinstance(img, dict) and clean_text(img.get("url"))
        ]
        gallery = dedupe_preserve_order(images)
        main_idx = item.get("mainPhotoIndex")
        if isinstance(main_idx, int) and 0 <= main_idx < len(images):
            primary_img = images[main_idx]
        else:
            primary_img = gallery[0] if gallery else None

        features_list = [clean_text(str(f)) for f in (item.get("features") or []) if clean_text(str(f))]
        features = {f: "Yes" for f in features_list}

        specs = {
            k: str(v)
            for k, v in (
                ("Make", make),
                ("Model", model),
                ("Variant", variant or None),
                ("Make Year", item.get("manufacturingYear") or year),
                ("Registration Year", item.get("registerYear")),
                ("Fuel Type", item.get("fuelType")),
                ("Transmission", item.get("transmission")),
                ("Color", item.get("color")),
                ("Owners", owners_num),
                ("Insurance", item.get("insurance")),
                ("RTO", reg_code),
                ("Displacement", item.get("displacement")),
                ("Max Power", item.get("maxPower")),
                ("Drive Type", item.get("driveType")),
            )
            if v not in (None, "")
        }

        return CarListing(
            source=self.source_name,
            segment="all",
            listing_id=lid,
            url=url,
            title=title,
            make=make,
            model=model,
            year=year,
            kms=kms,
            fuel_type=clean_text(item.get("fuelType")) or None,
            transmission=clean_text(item.get("transmission")) or None,
            ownership=ownership,
            owner_number=owners_num,
            color=clean_text(item.get("color")) or None,
            rto=reg_code,
            registration_number=reg_number,
            insurance_type=clean_text(item.get("insurance")) or None,
            price_inr=price_inr,
            price_raw=str(price_inr) if price_inr is not None else None,
            status=status,
            location=self.city_region,
            dealer_last_updated=clean_text(str(item.get("updatedAt") or "")) or None,
            description=clean_text(desc) or None,
            image_url=primary_img,
            gallery_images=gallery,
            features=features,
            specs=specs,
            raw_card={"slug": slug, "condition": item.get("condition")},
        )

    def iter_listing_pages(self) -> list[CarListing]:
        collected: list[CarListing] = []
        seen_ids: set[str] = set()
        page = 1
        while page <= 200:
            if self.stop_event.is_set():
                raise InterruptedError("Shutdown requested")
            resp = self.request("GET", self.api_url, params={"page": page, "limit": 100})
            data = resp.json()
            cars = data.get("cars") or []
            if not cars:
                break
            for item in cars:
                lid = str(item.get("_id") or item.get("slug") or "")
                if lid and lid not in seen_ids:
                    seen_ids.add(lid)
                    collected.append(self._parse_item(item))
            total_pages = int(data.get("totalPages") or 1)
            if page >= total_pages:
                break
            page += 1
        return collected

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        pass


Scraper = HariramCarsScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
