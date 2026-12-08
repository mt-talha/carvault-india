"""CarStreet India (New Delhi, Delhi NCR) crawler module."""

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
    is_non_car_vehicle,
    parse_int,
    parse_owner_number,
    parse_price_inr,
    parse_year_from_text,
    run_module_cli,
    xpath_class,
)


class CarStreetScraper(BaseDealerScraper):
    """Adapter for CarStreet India (`POST /allstock.php` HTML pagination)."""

    source_name = "carstreet"
    dealer_name = "CarStreet India"
    city_region = "New Delhi, Delhi NCR"
    base_url = "https://www.carstreetindia.com"
    default_delay = 0.25
    detail_workers = 6

    def _extract_cards(self, html_text: str) -> list[CarListing]:
        doc = lxml_html.fromstring(html_text)
        cards: list[CarListing] = []
        for box in doc.xpath(f'//div[{xpath_class("car-block-three")}]'):
            href = first_text(box, f'.//h6[{xpath_class("title")}]//a/@href')
            if not href:
                href = first_text(box, './/a[contains(@href, "/car/")]/@href')
            if not href:
                continue
            url = urljoin(self.base_url, href)
            slug_part = url.rstrip("/").split("/")[-1].removesuffix(".htm")
            listing_id = slug_part.split("_")[-1] if "_" in slug_part else slug_part

            title = (
                first_text(box, f'.//h6[{xpath_class("title")}]//a/@title')
                or first_text(box, f'.//h6[{xpath_class("title")}]//a')
            )
            if is_non_car_vehicle(title):
                continue
            price_raw = first_text(
                box,
                f'.//div[{xpath_class("product-price-container")}]//h6[contains(., "Fixed Price")]//span',
            ) or first_text(box, f'.//div[{xpath_class("product-price-container")}]//span')
            market_raw = first_text(
                box,
                f'.//div[{xpath_class("product-price-container")}]//h5//span',
            )
            img = first_text(box, f'.//div[{xpath_class("image-box")}]//img/@src') or None

            year: int | None = None
            fuel: str | None = None
            kms: int | None = None
            ownership: str | None = None
            pills: list[str] = []
            for li in box.xpath(".//ul/li"):
                text = clean_text(" ".join(li.xpath(".//text()")))
                if not text:
                    continue
                pills.append(text)
                low = text.lower()
                if "km" in low:
                    kms = parse_int(text)
                elif "owner" in low or "unregistered" in low and ownership is None and year is not None:
                    ownership = text
                elif any(f in low for f in ("petrol", "diesel", "electric", "hybrid", "cng")):
                    fuel = text
                elif re.fullmatch(r"(199\d|20[0-3]\d)", text):
                    year = int(text)

            reg_line = first_text(box, f'.//div[{xpath_class("product-other-detail-container")}]//h6[1]')
            reg_state = reg_line.split(":", 1)[-1].strip() if ":" in reg_line else reg_line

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
                    market_price_inr=parse_price_inr(market_raw),
                    year=year,
                    kms=kms,
                    fuel_type=fuel,
                    ownership=ownership,
                    owner_number=parse_owner_number(ownership),
                    location=reg_state or self.city_region,
                    image_url=urljoin(self.base_url, img) if img else None,
                    raw_card={"pills": pills, "reg": reg_line},
                )
            )
        return cards

    def iter_listing_pages(self) -> list[CarListing]:
        endpoint = urljoin(self.base_url, "/allstock.php")
        collected: list[CarListing] = []
        seen_ids: set[str] = set()
        page_num = 1

        while page_num <= 200:
            resp = self.request("POST", endpoint, data={"page": str(page_num), "url": ""})
            text = resp.text.strip()
            if not text or "No more products" in text:
                break
            batch = self._extract_cards(text)
            new_items = [c for c in batch if c.listing_id not in seen_ids]
            if not new_items:
                break
            collected.extend(new_items)
            seen_ids.update(c.listing_id for c in new_items)
            page_num += 1

        return collected

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        doc = lxml_html.fromstring(html_text)
        specs: dict[str, str] = {}

        for li in doc.xpath(f'//div[contains(@class, "overview-sec")]//ul[{xpath_class("list")}]/li'):
            label = first_text(li, "./span[1]")
            val = first_text(li, "./small[1]")
            if label and val and val != "--":
                specs[label] = val

        for tr in doc.xpath('//div[@id="accordionExample"]//table//tr'):
            label = first_text(tr, "./th[1]")
            val = first_text(tr, "./td[1]")
            if label and val and val != "--":
                specs[label] = val

        listing.specs = specs
        listing.year = listing.year or parse_year_from_text(specs.get("Reg. Year") or specs.get("Make Year"))
        listing.make_month_year = specs.get("Make Year")
        listing.kms = listing.kms or parse_int(specs.get("KM Driven"))
        listing.fuel_type = listing.fuel_type or specs.get("Fuel Type")
        listing.transmission = specs.get("Transmission")
        listing.ownership = listing.ownership or specs.get("No. of Owner")
        listing.owner_number = listing.owner_number or parse_owner_number(listing.ownership)
        listing.color = specs.get("Colour")
        listing.rto = specs.get("Reg. State")
        listing.registration_number = specs.get("Registration No")
        listing.warranty = specs.get("Warranty Validity")

        gallery = doc.xpath('//img[contains(@src, "uploads/stock-img")]/@src')
        listing.gallery_images = dedupe_preserve_order(
            [urljoin(self.base_url, g) for g in gallery]
        )


Scraper = CarStreetScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
