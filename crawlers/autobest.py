"""Autobest Emperio (New Delhi, Delhi NCR) crawler module."""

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


class AutobestScraper(BaseDealerScraper):
    """Adapter for Autobest Emperio (SSR `?page=1..N` paginated listing pages)."""

    source_name = "autobest"
    dealer_name = "Autobest Emperio"
    city_region = "New Delhi, Delhi NCR"
    base_url = "https://autobest.co.in"
    default_delay = 0.25
    detail_workers = 6

    def _extract_cards(self, html_text: str) -> tuple[list[CarListing], bool]:
        doc = lxml_html.fromstring(html_text)
        cards: list[CarListing] = []
        non_sold_found = False

        for box in doc.xpath(f'//div[@id="car-container"]//div[{xpath_class("innr__abecar")}]'):
            href = first_text(box, "./a[1]/@href")
            if not href:
                continue
            url = urljoin(self.base_url, href)
            listing_id = url.rstrip("/").split("/")[-1]
            title = (
                first_text(box, f'.//div[{xpath_class("abe_car_lfttxt")}]//span/@title')
                or first_text(box, f'.//div[{xpath_class("abe_car_lfttxt")}]//span')
            )
            price_raw = first_text(box, f'.//div[{xpath_class("abe_car_rghttxt")}]//p')
            year = parse_year_from_text(
                first_text(box, f'.//div[{xpath_class("abe_car_rghttxt")}]//span')
            )
            tag_raw = first_text(box, f'.//div[{xpath_class("carTag")}]')
            status = tag_raw.title() if tag_raw else "Available"
            if status.lower() != "sold":
                non_sold_found = True

            kms: int | None = None
            fuel: str | None = None
            transmission: str | None = None
            pills = [
                clean_text(" ".join(sp.xpath(".//text()")))
                for sp in box.xpath(f'.//div[{xpath_class("thmb__abe-infocar")}]//span')
            ]
            for val in pills:
                low = val.lower()
                if "km" in low:
                    kms = parse_int(val)
                elif any(t in low for t in ("manual", "automatic", "amt", "cvt", "dct")):
                    transmission = val
                elif any(f in low for f in ("petrol", "diesel", "electric", "hybrid", "cng")):
                    fuel = val

            img = first_text(box, f'.//div[{xpath_class("car_thumb_boxs")}]//img/@src') or None
            wa = first_text(box, './/a[contains(@href, "wa.me/")]/@href') or None
            tel = first_text(box, './/a[starts-with(@href, "tel:")]/@href')
            phone = tel.removeprefix("tel:") if tel.startswith("tel:") else None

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
                    fuel_type=fuel,
                    transmission=transmission,
                    location=self.city_region,
                    status=status,
                    contact_phone=phone,
                    whatsapp_url=wa,
                    image_url=urljoin(self.base_url, img) if img else None,
                    raw_card={"pills": pills, "tag": tag_raw},
                )
            )
        return cards, non_sold_found

    def iter_listing_pages(self) -> list[CarListing]:
        collected: list[CarListing] = []
        seen_ids: set[str] = set()
        page_num = 1

        while page_num <= 200:
            page_url = urljoin(self.base_url, f"/pre-owned-cars?page={page_num}")
            resp = self.request("GET", page_url)
            batch, has_non_sold = self._extract_cards(resp.text)
            new_items = [c for c in batch if c.listing_id not in seen_ids]
            if not new_items:
                break
            collected.extend(new_items)
            seen_ids.update(c.listing_id for c in new_items)

            # Pages 5..194 are purely historical sold listings; stop once a page is 100% sold
            if not has_non_sold:
                break
            page_num += 1

        return collected

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        doc = lxml_html.fromstring(html_text)
        specs: dict[str, str] = {}

        for li in doc.xpath('//div[@id="v-pills-tabContent"]//li'):
            label = first_text(li, f'.//div[{xpath_class("hd__itms")}]')
            val = first_text(li, f'.//div[{xpath_class("vlu__itmss")}]')
            if label and val:
                specs[label] = val

        for row in doc.xpath(f'//div[{xpath_class("innrcardtlinfolst")}]'):
            text = clean_text(" ".join(row.xpath(".//text()")))
            if "Owners" in text and "Ownership" not in specs:
                specs["Ownership"] = text.replace("Owners", "").strip()

        listing.specs = specs
        if specs.get("Location"):
            listing.location = f"{specs['Location']}, {self.city_region}"
        listing.color = specs.get("color") or specs.get("Color")
        listing.registration_number = specs.get("Registration Number")
        listing.registration_type = specs.get("Registration Type")
        listing.make_month_year = specs.get("Year Of Manufacturing")
        listing.insurance_type = specs.get("Insurance Type")
        listing.insurance_validity = specs.get("Insurance Date")
        listing.warranty = specs.get("Warranty Date") or specs.get("Warranty")
        listing.ownership = specs.get("Ownership")
        listing.owner_number = parse_owner_number(listing.ownership)

        desc = first_text(doc, f'//div[{xpath_class("tbs__prahedstxts")}]')
        if desc:
            listing.description = desc

        gallery = doc.xpath('//img[contains(@src, "/uploads/car/")]/@src')
        listing.gallery_images = dedupe_preserve_order(
            [urljoin(self.base_url, g) for g in gallery]
        )


Scraper = AutobestScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
