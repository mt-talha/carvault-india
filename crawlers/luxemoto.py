"""Luxe Moto (Kochi, Kerala) crawler module."""

from __future__ import annotations

import re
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
    parse_price_inr,
    parse_year_from_text,
    run_module_cli,
)


class LuxeMotoScraper(BaseDealerScraper):
    """Adapter for Luxe Moto Kochi (`/luxe-garage` + `/luxe-mini-garage`)."""

    source_name = "luxemoto"
    dealer_name = "Luxe Moto"
    city_region = "Kochi, Kerala"
    base_url = "https://luxemoto.in"
    default_delay = 0.25
    detail_workers = 6

    SEGMENTS = (
        ("luxe", "/luxe-garage"),
        ("mini", "/luxe-mini-garage"),
    )

    def _extract_cards(self, html_text: str, segment: str) -> list[CarListing]:
        doc = lxml_html.fromstring(html_text)
        cards: list[CarListing] = []
        for card in doc.xpath('//div[@data-framer-name="CarCard"]'):
            href = first_text(
                card,
                './/a[contains(@href, "/luxe-cars/") or contains(@href, "/luxemini-cars/")]/@href',
            )
            if not href:
                continue
            url = urljoin(self.base_url + "/", href.lstrip("./"))
            listing_id = url.rstrip("/").split("/")[-1]
            text = clean_text(" ".join(card.xpath(".//text()")))

            price_m = re.search(r"₹\s*[\d,\.]+\s*(?:L|Lakhs?|Cr|Crores?)?", text, re.I)
            price_raw = price_m.group(0) if price_m else ""
            kms_m = re.search(r"([\d,]+)\s*kms?", text, re.I)
            kms = parse_int(kms_m.group(1)) if kms_m else None
            year = parse_year_from_text(text)

            fuel: str | None = None
            for f in ("PETROL", "DIESEL", "ELECTRIC", "HYBRID", "CNG"):
                if f in text.upper():
                    fuel = f.title()
                    break

            if "SOLD" in text.upper():
                status = "Sold"
            elif "BOOKED" in text.upper():
                status = "Booked"
            else:
                status = "Available"

            # Title sits after status ("In-Stock" / "SOLD" / "BOOKED") and before kms bullet
            title_m = re.search(
                r"(?:In-Stock|In Stock|SOLD|BOOKED)\s+(?:199\d|20[0-3]\d)?\s*(.+?)\s+\d[\d,]*\s*kms?",
                text,
                re.I,
            )
            title = clean_text(title_m.group(1)) if title_m else listing_id.replace("-", " ").title()
            img = first_text(card, './/img[contains(@src, "framerusercontent")]/@src') or None

            make, model = infer_make_model(title)
            cards.append(
                CarListing(
                    source=self.source_name,
                    segment=segment,
                    listing_id=listing_id,
                    url=url,
                    title=title,
                    make=make,
                    model=model,
                    price_inr=parse_price_inr(price_raw),
                    price_raw=price_raw or None,
                    year=year,
                    kms=kms,
                    fuel_type=fuel,
                    location=self.city_region,
                    status=status,
                    image_url=img,
                    raw_card={"text": text},
                )
            )
        return cards

    def iter_listing_pages(self) -> list[CarListing]:
        seen: set[str] = set()
        results: list[CarListing] = []
        for segment, path in self.SEGMENTS:
            resp = self.request("GET", urljoin(self.base_url, path))
            for item in self._extract_cards(resp.text, segment):
                if item.listing_id not in seen:
                    seen.add(item.listing_id)
                    results.append(item)
        return results

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        doc = lxml_html.fromstring(html_text)
        body_text = clean_text(" ".join(doc.xpath("//body//text()")))
        specs: dict[str, str] = {}

        for key, pat in (
            ("Year", r"\bYear\s+((?:199\d|20[0-3]\d))"),
            ("Exterior Color", r"\bExterior Color\s+([A-Za-z ]+?)(?=\s+(?:Fuel Type|KMS Driven|Transmission|Enquire))"),
            ("Fuel Type", r"\bFuel Type\s+([A-Za-z+ ]+?)(?=\s+(?:KMS Driven|Transmission|Enquire))"),
            ("KMS Driven", r"\bKMS Driven\s+([\d,]+\s*kms?)"),
        ):
            m = re.search(pat, body_text, re.I)
            if m:
                specs[key] = clean_text(m.group(1))

        listing.specs = specs
        listing.color = specs.get("Exterior Color")
        listing.fuel_type = listing.fuel_type or specs.get("Fuel Type")
        listing.kms = listing.kms or parse_int(specs.get("KMS Driven"))
        listing.year = listing.year or parse_year_from_text(specs.get("Year"))

        gallery = [
            src
            for src in doc.xpath('//img[contains(@src, "framerusercontent.com/images/")]/@src')
            if "width=1280" in src or "width=1600" in src or "width=1920" in src or "width=" not in src
        ]
        listing.gallery_images = dedupe_preserve_order(gallery)


Scraper = LuxeMotoScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
