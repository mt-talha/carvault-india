"""Luxury Ride (North India: Gurgaon, Chandigarh, Dehradun, Jaipur, Karnal) crawler module."""

from __future__ import annotations

import json
import re
from urllib.parse import urljoin

import httpx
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
    xpath_class,
)


class LuxuryRideScraper(BaseDealerScraper):
    """Adapter for Luxury Ride (WordPress TF-Car-Listing SSR page/N pagination)."""

    source_name = "luxuryride"
    dealer_name = "Luxury Ride"
    city_region = "North India (Gurgaon / Chandigarh / Dehradun / Jaipur / Karnal)"
    base_url = "https://luxuryrideofficial.com"
    default_delay = 0.25
    detail_workers = 6

    def _extract_cards(self, html_text: str) -> list[CarListing]:
        doc = lxml_html.fromstring(html_text)
        cards: list[CarListing] = []
        for post in doc.xpath(f'//div[{xpath_class("listing-post")}]'):
            href = first_text(post, f'.//h3[{xpath_class("title")}]//a/@href')
            if not href:
                continue
            url = urljoin(self.base_url, href)
            listing_id = first_text(post, './/*[@data-listing-id]/@data-listing-id')
            if not listing_id:
                listing_id = url.rstrip("/").split("/")[-1]
            title = first_text(post, f'.//h3[{xpath_class("title")}]//a')
            body_type = first_text(post, f'.//a[{xpath_class("car-body")}]') or None
            year = parse_year_from_text(first_text(post, f'.//span[{xpath_class("date-car")}]'))
            kms = parse_int(first_text(post, f'.//li[{xpath_class("mileages")}]'))
            fuel = first_text(post, f'.//li[{xpath_class("fuel")}]') or None
            color = first_text(post, f'.//li[{xpath_class("color")}]') or None
            price_raw = first_text(post, f'.//div[{xpath_class("price")}]//span[{xpath_class("sale_price")}]')
            img = first_text(post, f'.//img[{xpath_class("swiper-image")}]/@src') or None
            if not img:
                img = first_text(post, f'.//img[{xpath_class("swiper-image")}]/@data-src') or None

            gallery: list[str] = []
            gallery_attr = first_text(post, './/*[@data-gallery]/@data-gallery')
            if gallery_attr:
                try:
                    parsed = json.loads(gallery_attr)
                    if isinstance(parsed, list):
                        gallery = dedupe_preserve_order([str(g) for g in parsed])
                except json.JSONDecodeError:
                    pass

            card_text = clean_text(" ".join(post.xpath(f'./div[{xpath_class("featured-property")}]//text()'))).lower()
            if "sold" in card_text:
                status = "Sold"
            elif "booked" in card_text:
                status = "Booked"
            else:
                status = "Available"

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
                    body_type=body_type,
                    color=color,
                    location=self.city_region,
                    status=status,
                    image_url=urljoin(self.base_url, img) if img else None,
                    gallery_images=[urljoin(self.base_url, g) for g in gallery],
                )
            )
        return cards

    def iter_listing_pages(self) -> list[CarListing]:
        collected: list[CarListing] = []
        seen_ids: set[str] = set()
        page_num = 1

        while page_num <= 200:
            path = "/lrbuycar/" if page_num == 1 else f"/lrbuycar/page/{page_num}/"
            try:
                resp = self.request("GET", urljoin(self.base_url, path))
            except httpx.HTTPStatusError as exc:
                if page_num > 1 and exc.response.status_code == 404:
                    break
                raise
            batch = self._extract_cards(resp.text)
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

        for row in doc.xpath(f'//div[{xpath_class("tfcl-listing-overview")}]//*[self::li or self::div[{xpath_class("item")}]]'):
            text = clean_text(" ".join(row.xpath(".//text()")))
            if ":" in text and len(text) < 120:
                k, v = text.split(":", 1)
                if k.strip() and v.strip():
                    specs[k.strip()] = v.strip()

        loc = first_text(doc, f'//div[{xpath_class("tfcl-listing-location")}]')
        if loc:
            loc_clean = re.sub(r"^Location\s*", "", loc, flags=re.I).strip()
            if loc_clean:
                listing.location = loc_clean

        listing.specs = specs
        listing.transmission = specs.get("Transmission")
        listing.fuel_type = listing.fuel_type or specs.get("Fuel Type")
        listing.color = listing.color or specs.get("Color")
        listing.year = listing.year or parse_year_from_text(specs.get("Year"))

        features: dict[str, str] = {}
        for sec in doc.xpath(f'//div[{xpath_class("tfcl-listing-features")}]//li'):
            feat = clean_text(" ".join(sec.xpath(".//text()")))
            if feat:
                features[feat] = "Yes"
        if features:
            listing.features = features

        if not listing.gallery_images:
            gallery = doc.xpath(f'//div[{xpath_class("listing-gallery-item")}]//img/@src')
            listing.gallery_images = dedupe_preserve_order(gallery)


Scraper = LuxuryRideScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
