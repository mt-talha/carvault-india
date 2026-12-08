"""Harman Motors (Kochi, Kerala) crawler module."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urljoin

from lxml import html as lxml_html

from crawlers.base import (
    BaseDealerScraper,
    CarListing,
    clean_text,
    dedupe_preserve_order,
    first_text,
    infer_make_model,
    parse_int,
    parse_owner_number,
    parse_price_inr,
    parse_year_from_text,
    run_module_cli,
)


class HarmanMotorsScraper(BaseDealerScraper):
    """Adapter for Harman Motors Kochi (Next.js `/cars` RSC payload + `/cars/<slug>`)."""

    source_name = "harmanmotors"
    dealer_name = "Harman Motors"
    city_region = "Kochi, Kerala"
    base_url = "https://harmanmotors.in"
    default_delay = 0.25
    detail_workers = 6

    def _extract_embedded_cars(self, html_text: str) -> list[dict[str, Any]]:
        unescaped = html_text.replace('\\"', '"')
        match = re.search(r'\[\{"id":"[^"]+","name":', unescaped)
        if not match:
            return []
        try:
            data, _ = json.JSONDecoder().raw_decode(unescaped, match.start())
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def iter_listing_pages(self) -> list[CarListing]:
        if self.stop_event.is_set():
            raise InterruptedError("Shutdown requested")
        resp = self.request("GET", urljoin(self.base_url, "/cars"))
        raw_cars = self._extract_embedded_cars(resp.text)

        seen_ids: set[str] = set()
        results: list[CarListing] = []
        for item in raw_cars:
            if not isinstance(item, dict):
                continue
            href = clean_text(item.get("href"))
            slug = href.rstrip("/").split("/")[-1] if href else clean_text(str(item.get("id") or ""))
            if not slug or slug in seen_ids:
                continue
            seen_ids.add(slug)

            url = urljoin(self.base_url, href or f"/cars/{slug}")
            raw_name = clean_text(item.get("name"))
            brand = clean_text(item.get("brand")) or None
            if brand and raw_name and not raw_name.lower().startswith(brand.lower()):
                title = f"{brand} {raw_name}"
            else:
                title = raw_name or slug.replace("-", " ").title()

            make, model = infer_make_model(title)
            make = make or (brand.title() if brand else None)

            price_raw = clean_text(item.get("price"))
            price_inr = parse_price_inr(price_raw)
            if not price_inr and item.get("priceNum"):
                price_inr = round(float(item["priceNum"]) * 100_000)

            kms = item.get("mileageNum")
            if kms is None:
                kms = parse_int(item.get("mileage"))

            color = clean_text(item.get("color"))
            if color in ("-", "—", "N/A"):
                color = ""

            ownership = clean_text(item.get("ownership")) or None
            owner_num = parse_owner_number(ownership)
            loc = clean_text(item.get("location"))
            location = f"{loc}, Kerala" if loc and "kerala" not in loc.lower() else (loc or self.city_region)

            img = clean_text(item.get("image")) or None
            badge = clean_text(item.get("badge"))
            status = "Sold" if "sold" in badge.lower() else ("Booked" if "book" in badge.lower() else "Available")

            results.append(
                CarListing(
                    source=self.source_name,
                    segment="all",
                    listing_id=slug,
                    url=url,
                    title=title,
                    make=make,
                    model=model,
                    year=parse_int(str(item.get("year") or "")),
                    kms=int(kms) if kms is not None else None,
                    fuel_type=clean_text(item.get("fuel")) or None,
                    transmission=clean_text(item.get("transmission")) or None,
                    body_type=clean_text(item.get("bodyType") or item.get("category")) or None,
                    ownership=ownership,
                    owner_number=owner_num,
                    color=color or None,
                    price_inr=price_inr,
                    price_raw=price_raw or None,
                    status=status,
                    location=location,
                    image_url=img,
                    gallery_images=[img] if img else [],
                    raw_card={"id": item.get("id"), "badge": badge},
                )
            )
        return results

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        doc = lxml_html.fromstring(html_text)
        specs: dict[str, str] = {}
        for item in doc.xpath('//dl[contains(@class, "overviewGrid")]/div'):
            k = first_text(item, ".//dt")
            v = first_text(item, ".//dd")
            if k and v and v not in ("-", "—", "N/A"):
                specs[k] = v

        if specs:
            listing.specs = specs
        listing.year = listing.year or parse_year_from_text(specs.get("Year"))
        listing.kms = listing.kms or parse_int(specs.get("KM DRIVEN"))
        listing.fuel_type = listing.fuel_type or specs.get("Fuel") or None
        listing.transmission = listing.transmission or specs.get("Transmission") or None
        listing.color = listing.color or specs.get("Color") or None
        listing.body_type = listing.body_type or specs.get("Body Type") or None

        reg = specs.get("Registration")
        if reg:
            listing.registration_number = reg.upper()
            m_rto = re.match(r"([A-Z]{2})[-\s]?(\d{1,2})", reg.upper())
            if m_rto:
                listing.rto = f"{m_rto.group(1)}{m_rto.group(2).zfill(2)}"

        if not listing.ownership and specs.get("Owners"):
            listing.ownership = specs["Owners"]
            listing.owner_number = parse_owner_number(specs["Owners"])

        gallery = [
            src
            for src in doc.xpath('//img/@src')
            if ("imagedelivery.net" in src or "admin.harmanmotors.in/uploads/" in src)
        ]
        if gallery:
            listing.gallery_images = dedupe_preserve_order(gallery)
            listing.image_url = listing.image_url or listing.gallery_images[0]

        tel = first_text(doc, '//a[starts-with(@href, "tel:")]/@href')
        if tel.startswith("tel:"):
            listing.contact_phone = tel.removeprefix("tel:").strip()
        wa = first_text(doc, '//a[contains(@href, "wa.me/")]/@href')
        if wa:
            listing.whatsapp_url = wa


Scraper = HarmanMotorsScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
