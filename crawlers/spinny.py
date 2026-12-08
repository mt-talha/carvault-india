"""Spinny (Pan-India platform across major Indian hubs) crawler module."""

from __future__ import annotations

from typing import Any

from crawlers.base import (
    BaseDealerScraper,
    CarListing,
    clean_text,
    dedupe_preserve_order,
    parse_int,
    run_module_cli,
)


class SpinnyScraper(BaseDealerScraper):
    """Adapter for Spinny's v3 JSON listing API (all vehicle attributes returned inline)."""

    source_name = "spinny"
    dealer_name = "Spinny"
    city_region = "Pan-India (All Hubs)"
    dealer_type = "platform"
    base_url = "https://www.spinny.com"
    api_url = "https://api.spinny.com/v3/api/listing/v3/"
    default_delay = 0.2
    detail_workers = 1
    requires_detail_fetch = False

    DEFAULT_CITIES = (
        "delhi-ncr",
        "mumbai",
        "bangalore",
        "hyderabad",
        "pune",
        "chennai",
        "ahmedabad",
        "kolkata",
        "jaipur",
        "chandigarh",
        "kochi",
        "lucknow",
        "indore",
        "surat",
        "coimbatore",
    )

    def __init__(
        self,
        delay: float | None = None,
        timeout: float = 25.0,
        stop_event: Any = None,
        cities: tuple[str, ...] | None = None,
    ) -> None:
        super().__init__(delay=delay, timeout=timeout, stop_event=stop_event)
        self.cities = cities

    def _parse_item(self, item: dict) -> CarListing:
        lid = str(item["id"])
        make = clean_text(item.get("make")) or None
        model = clean_text(item.get("model")) or None
        variant = clean_text(item.get("variant"))
        title = clean_text(f"{make or ''} {model or ''} {variant}")
        price = item.get("price")
        price_inr = round(float(price)) if price is not None else None
        perm_url = item.get("permanent_url") or f"/buy-used-cars/{lid}/"

        if item.get("sold"):
            status = "Sold"
        elif item.get("booked"):
            status = "Booked"
        elif item.get("upcoming"):
            status = "Upcoming"
        elif item.get("is_max_certified") or item.get("is_assured_plus"):
            status = "Certified"
        else:
            status = "Available"

        gallery = []
        for img_obj in item.get("images") or []:
            abs_url = ((img_obj.get("file") or {}).get("absurl") or "").strip()
            if abs_url.startswith("//"):
                abs_url = "https:" + abs_url
            if abs_url:
                gallery.append(abs_url)
        gallery = dedupe_preserve_order(gallery)

        specs = {
            k: str(v)
            for k, v in (
                ("Make", make),
                ("Model", model),
                ("Variant", variant or None),
                ("Make Year", item.get("make_year")),
                ("Registration Year", item.get("registration_year")),
                ("Fuel Type", item.get("fuel_type")),
                ("Transmission", item.get("transmission")),
                ("Body Type", item.get("body_type")),
                ("Color", item.get("color")),
                ("RTO", item.get("rto")),
                ("Owners", item.get("no_of_owners")),
                ("Hub", item.get("hub")),
                ("Insurance Validity", item.get("applicable_insurance_validity")),
            )
            if v not in (None, "")
        }

        perks = [
            clean_text(str(p.get("heading") or p.get("title") or ""))
            for p in (item.get("perks_v2") or item.get("perks") or [])
            if isinstance(p, dict)
        ]

        emi_val = item.get("emi")
        return CarListing(
            source=self.source_name,
            segment=clean_text(item.get("procurement_category")) or "assured",
            listing_id=lid,
            url=f"{self.base_url}{perm_url}",
            title=title,
            make=make,
            model=model,
            year=parse_int(str(item.get("make_year") or "")),
            kms=parse_int(str(item.get("mileage") or "")),
            fuel_type=clean_text(item.get("fuel_type")).title() or None,
            transmission=clean_text(item.get("transmission")).title() or None,
            body_type=clean_text(item.get("body_type")).title() or None,
            owner_number=parse_int(str(item.get("no_of_owners") or "")),
            ownership=f"{item['no_of_owners']} Owner" if item.get("no_of_owners") else None,
            color=clean_text(item.get("color")) or None,
            rto=clean_text(item.get("rto")) or None,
            insurance_validity=clean_text(str(item.get("applicable_insurance_validity") or "")) or None,
            price_inr=price_inr,
            price_raw=str(price_inr) if price_inr is not None else None,
            emi_inr=round(float(emi_val)) if emi_val is not None else None,
            status=status,
            is_certified=bool(item.get("is_max_certified") or item.get("is_assured_plus")),
            location=clean_text(item.get("hub") or item.get("city")) or None,
            shortlisted_count=parse_int(str(item.get("shortlist_count") or "")),
            dealer_last_updated=clean_text(str(item.get("latest_publish_date") or "")) or None,
            image_url=gallery[0] if gallery else None,
            gallery_images=gallery,
            benefits=dedupe_preserve_order(perks),
            specs=specs,
            raw_card={"city": item.get("city"), "hub_id": item.get("hub_id")},
        )

    def iter_listing_pages(self) -> list[CarListing]:
        collected: list[CarListing] = []
        seen_ids: set[str] = set()

        # When cities is None, crawl pan-India directly without city filter (~8.7k+ listings across all hubs).
        city_targets: list[str | None] = list(self.cities) if self.cities else [None]
        for city in city_targets:
            if self.stop_event.is_set():
                raise InterruptedError("Shutdown requested")
            page_num = 1
            while page_num <= 500:
                params: dict[str, str] = {
                    "page": str(page_num),
                    "show_max_on_assured": "true",
                    "size": "100",
                }
                if city:
                    params["city"] = city
                resp = self.request("GET", self.api_url, params=params)
                data = resp.json()
                results = data.get("results") or []
                if not results:
                    break
                for item in results:
                    lid = str(item.get("id", ""))
                    if lid and lid not in seen_ids:
                        seen_ids.add(lid)
                        collected.append(self._parse_item(item))
                if not data.get("next"):
                    break
                page_num += 1

        return collected

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        pass


Scraper = SpinnyScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
