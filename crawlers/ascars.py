"""AS Cars (Hyderabad, Telangana) crawler module."""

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
    parse_owner_number,
    run_module_cli,
)


class AsCarsScraper(BaseDealerScraper):
    """Adapter for AS Cars Hyderabad via public Supabase catalog REST endpoint."""

    source_name = "ascars"
    dealer_name = "AS Cars"
    city_region = "Hyderabad, Telangana"
    base_url = "https://www.ascars.in"
    supabase_url = "https://bwfgewulxivjmvowjudn.supabase.co/rest/v1/Car"
    supabase_anon_key = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImJ3Zmdld3VseGl2am12b3dqdWRuIiwicm9sZSI6ImFub24iLCJpYXQiOjE3Nzk5NDIxOTUsImV4cCI6MjA5NTUxODE5NX0."
        "8EK4H_0uvSgvPhG83HjNCcxlrJS7Kqlbu0f6BnHde0M"
    )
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
        lid = str(item.get("id") or "")
        brand = clean_text(item.get("brand")) or None
        name = clean_text(item.get("name")) or ""

        if brand and name and name.lower().startswith(brand.lower()):
            raw_title = name
        else:
            raw_title = clean_text(f"{brand or ''} {name}")
        title = raw_title or lid
        make, model = infer_make_model(title)
        make = brand or make

        year = parse_int(str(item.get("year") or ""))
        kms = parse_int(str(item.get("km") or ""))
        base_price_raw = item.get("price")
        base_price = round(float(base_price_raw)) if base_price_raw not in (None, "", 0) else None

        price_inr = base_price
        market_price_inr: int | None = None
        savings_inr: int | None = None
        for off in item.get("offers") or []:
            if not isinstance(off, dict):
                continue
            off_price = off.get("offerprice")
            if off.get("isactive") and off_price not in (None, "", 0):
                op = round(float(off_price))
                if base_price and 0 < op < base_price:
                    market_price_inr = base_price
                    price_inr = op
                    savings_inr = base_price - op
                    break

        emi_raw = item.get("emi")
        emi_inr = round(float(emi_raw)) if emi_raw not in (None, "", 0) else None

        desc = item.get("description") or None
        owner_number: int | None = None
        ownership: str | None = None
        if desc:
            m_own = re.search(r"\b(\d+(?:st|nd|rd|th)?|single|first|second|third)\s+owner\b", desc, re.I)
            if m_own:
                ownership = clean_text(m_own.group(0)).title()
                owner_number = parse_owner_number(m_own.group(1))

        media = sorted(
            [m for m in (item.get("media") or []) if isinstance(m, dict) and clean_text(m.get("publicurl"))],
            key=lambda m: (not bool(m.get("iscover")), str(m.get("createdat") or "")),
        )
        gallery = dedupe_preserve_order([clean_text(m.get("publicurl")) for m in media])

        raw_status = clean_text(str(item.get("status") or "")).lower()
        if "sold" in raw_status:
            status = "Sold"
        elif "book" in raw_status:
            status = "Booked"
        else:
            status = "Available"

        specs = {
            k: str(v)
            for k, v in (
                ("Make", make),
                ("Model", model),
                ("Make Year", year),
                ("Fuel Type", item.get("fuel")),
                ("Transmission", item.get("transmission")),
                ("Owner", ownership),
            )
            if v not in (None, "")
        }

        return CarListing(
            source=self.source_name,
            segment="all",
            listing_id=lid,
            url=f"{self.base_url}/cars/{lid}",
            title=title,
            make=make,
            model=model,
            year=year,
            kms=kms,
            fuel_type=clean_text(item.get("fuel")) or None,
            transmission=clean_text(item.get("transmission")) or None,
            ownership=ownership,
            owner_number=owner_number,
            price_inr=price_inr,
            price_raw=str(price_inr) if price_inr is not None else None,
            market_price_inr=market_price_inr,
            savings_inr=savings_inr,
            emi_inr=emi_inr,
            status=status,
            location=self.city_region,
            dealer_last_updated=clean_text(str(item.get("updatedat") or "")) or None,
            description=clean_text(desc) or None,
            whatsapp_url="https://wa.me/919392583393",
            image_url=gallery[0] if gallery else None,
            gallery_images=gallery,
            specs=specs,
            raw_card={"id": lid, "brand": brand, "name": name},
        )

    def iter_listing_pages(self) -> list[CarListing]:
        if self.stop_event.is_set():
            raise InterruptedError("Shutdown requested")
        resp = self.request(
            "GET",
            self.supabase_url,
            params={
                "select": "*,media:Carmedia(*),offers:Offer(*)",
                "ispublished": "eq.true",
                "status": "eq.available",
                "order": "createdat.desc",
            },
            headers={
                "apikey": self.supabase_anon_key,
                "Authorization": f"Bearer {self.supabase_anon_key}",
            },
        )
        rows = resp.json()
        if not isinstance(rows, list):
            return []
        collected: list[CarListing] = []
        seen: set[str] = set()
        for row in rows:
            lid = str(row.get("id") or "")
            if lid and lid not in seen:
                seen.add(lid)
                collected.append(self._parse_item(row))
        return collected

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        pass


Scraper = AsCarsScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
