"""Autolounge India (Ludhiana, Punjab) crawler module."""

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
    parse_owner_number,
    parse_price_inr,
    parse_year_from_text,
    run_module_cli,
    xpath_class,
)


class AutoloungeScraper(BaseDealerScraper):
    """Adapter for Autolounge India (WordPress `/inventory/page/{n}/` SSR)."""

    source_name = "autolounge"
    dealer_name = "Autolounge India"
    city_region = "Ludhiana, Punjab"
    base_url = "https://www.autoloungeindia.in"
    default_delay = 0.25
    detail_workers = 6

    def _extract_cards(self, html_text: str) -> tuple[list[CarListing], bool]:
        doc = lxml_html.fromstring(html_text)
        cards: list[CarListing] = []
        for li in doc.xpath(f'//li[{xpath_class("car-list-grid")}]'):
            href = first_text(li, f'.//div[{xpath_class("bike-title")}]//h3//a/@href')
            if not href:
                href = first_text(li, f'.//div[{xpath_class("bike-front")}]//a/@href')
            if not href:
                continue
            url = urljoin(self.base_url, href)
            listing_id = url.rstrip("/").split("/")[-1]
            title = first_text(li, f'.//div[{xpath_class("bike-title")}]//h3')
            price_raw = first_text(li, f'.//div[{xpath_class("bike-title")}]//h4')
            status = "Sold" if "sold" in price_raw.lower() else "Available"
            img = first_text(li, f'.//div[{xpath_class("bike-front")}]//img/@src') or None
            wa = first_text(li, './/a[contains(@href, "whatsapp.com")]/@href') or None
            tel = first_text(li, './/a[starts-with(@href, "tel:")]/@href')
            phone = tel.removeprefix("tel:") if tel.startswith("tel:") else None

            info_text = first_text(li, f'.//div[{xpath_class("bike-info-details")}]')
            year = parse_year_from_text(info_text) or parse_year_from_text(title)
            kms: int | None = None
            ownership: str | None = None
            for span in li.xpath(f'.//div[{xpath_class("bike-info-details")}]//li | .//div[{xpath_class("bike-info-details")}]//p | .//div[{xpath_class("bike-info-details")}]//span'):
                val = clean_text(" ".join(span.xpath(".//text()")))
                if not val:
                    continue
                if "owner" in val.lower():
                    ownership = val
                elif re.fullmatch(r"[\d,]+", val) and not re.fullmatch(r"(199\d|20[0-3]\d)", val):
                    kms = int(val.replace(",", ""))

            make, model = infer_make_model(title)
            cards.append(
                CarListing(
                    source=self.source_name,
                    segment="all",
                    listing_id=listing_id,
                    url=url,
                    title=title,
                    make=make,
                    model=model,
                    price_inr=parse_price_inr(price_raw),
                    price_raw=price_raw or None,
                    year=year,
                    kms=kms,
                    fuel_type=None,
                    ownership=ownership,
                    owner_number=parse_owner_number(ownership),
                    location=self.city_region,
                    status=status,
                    contact_phone=phone,
                    whatsapp_url=wa,
                    image_url=urljoin(self.base_url, img) if img else None,
                )
            )
        has_next = bool(doc.xpath(f'//a[{xpath_class("next")}]'))
        return cards, has_next

    def iter_listing_pages(self) -> list[CarListing]:
        collected: list[CarListing] = []
        seen_ids: set[str] = set()
        page_num = 1
        max_pages = 200

        while page_num <= max_pages:
            path = "/inventory/" if page_num == 1 else f"/inventory/page/{page_num}/"
            resp = self.request("GET", urljoin(self.base_url, path))
            batch, has_next = self._extract_cards(resp.text)
            new_items = [c for c in batch if c.listing_id not in seen_ids]
            if not new_items:
                break
            collected.extend(new_items)
            seen_ids.update(c.listing_id for c in new_items)

            if not has_next:
                break
            page_num += 1

        return collected

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        doc = lxml_html.fromstring(html_text)
        specs: dict[str, str] = {}
        for li in doc.xpath(f'//ul[{xpath_class("feat-list-car")}]/li'):
            val = first_text(li, "./span[1]")
            full = clean_text(" ".join(li.xpath(".//text()")))
            label = full.removesuffix(val).strip() if val and full.endswith(val) else full
            if label and val:
                specs[label] = val

        listing.specs = specs
        listing.year = listing.year or parse_year_from_text(specs.get("Registration Year"))
        listing.kms = listing.kms or parse_int(specs.get("Kms Done"))
        listing.fuel_type = listing.fuel_type or specs.get("Fuel Type") or specs.get("Fuel")
        listing.ownership = listing.ownership or specs.get("Ownership")
        listing.owner_number = listing.owner_number or parse_owner_number(listing.ownership)
        listing.rto = specs.get("Reg. State")
        listing.insurance_validity = specs.get("Insurance")

        desc = first_text(doc, f'//div[{xpath_class("bike-desription")}]')
        if desc:
            listing.description = desc
            low = desc.lower()
            if not listing.fuel_type:
                for fuel in ("Petrol", "Diesel", "Electric", "Hybrid", "CNG"):
                    if fuel.lower() in low:
                        listing.fuel_type = fuel
                        break

        gallery = doc.xpath('//div[contains(@class, "carousel-item")]//img/@src')
        listing.gallery_images = dedupe_preserve_order(gallery)


Scraper = AutoloungeScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
