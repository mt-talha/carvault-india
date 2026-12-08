"""Cherish Cars (Delhi) crawler module."""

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


class CherishCarsScraper(BaseDealerScraper):
    """Adapter for Cherish Cars Delhi (`/inventory` + `/brand/*` + `/inventry-details/*`)."""

    source_name = "cherishcars"
    dealer_name = "Cherish Cars"
    city_region = "Delhi"
    base_url = "https://www.cherishcars.com"
    default_delay = 0.25
    detail_workers = 6

    def _extract_cards(self, html_text: str) -> list[CarListing]:
        doc = lxml_html.fromstring(html_text)
        cards: list[CarListing] = []
        for box in doc.xpath(f'//div[{xpath_class("car-info-box")}]'):
            href = first_text(box, './/a[contains(@href, "inventry-details")]/@href')
            if not href:
                continue
            url = urljoin(self.base_url + "/", href)
            listing_id = url.rstrip("/").split("/")[-1]
            img = first_text(box, './/img/@src') or None
            alt = first_text(box, './/img/@alt')

            # Parent/sibling container typically holds title, price, and bullets
            parent = box.getparent()
            block_text = clean_text(" ".join(parent.xpath(".//text()"))) if parent is not None else alt
            title = alt or first_text(parent, ".//h6//a") if parent is not None else alt
            title = clean_text(title) or listing_id.replace("-", " ").title()

            price_m = re.search(r"₹\s*[\d,]+", block_text)
            price_raw = price_m.group(0) if price_m else ""
            year = parse_year_from_text(title) or parse_year_from_text(block_text)
            make, model = infer_make_model(re.sub(r"\s*-\s*", " ", title))

            cards.append(
                CarListing(
                    source=self.source_name,
                    segment="all",
                    listing_id=listing_id,
                    url=url,
                    title=title,
                    make=make,
                    model=model,
                    year=year,
                    kms=None,
                    fuel_type=None,
                    price_inr=parse_price_inr(price_raw),
                    price_raw=price_raw or None,
                    status="Available",
                    location=self.city_region,
                    image_url=urljoin(self.base_url + "/", img) if img else None,
                    raw_card={"text": block_text[:200]},
                )
            )
        return cards

    def iter_listing_pages(self) -> list[CarListing]:
        seen_ids: set[str] = set()
        results: list[CarListing] = []
        brand_urls: list[str] = []

        for path in ("/inventory", "/"):
            if self.stop_event.is_set():
                raise InterruptedError("Shutdown requested")
            resp = self.request("GET", urljoin(self.base_url, path))
            for item in self._extract_cards(resp.text):
                if item.listing_id not in seen_ids:
                    seen_ids.add(item.listing_id)
                    results.append(item)
            doc = lxml_html.fromstring(resp.text)
            for b_href in doc.xpath('//a[contains(@href, "/brand/")]/@href'):
                brand_urls.append(urljoin(self.base_url + "/", b_href))

        for b_url in dedupe_preserve_order(brand_urls):
            if self.stop_event.is_set():
                raise InterruptedError("Shutdown requested")
            resp = self.request("GET", b_url)
            for item in self._extract_cards(resp.text):
                if item.listing_id not in seen_ids:
                    seen_ids.add(item.listing_id)
                    results.append(item)

        return results

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        doc = lxml_html.fromstring(html_text)
        h1 = first_text(doc, "//h1") or first_text(doc, "//h2")
        if h1 and "vehicle overview" not in h1.lower():
            listing.title = h1
            make, model = infer_make_model(re.sub(r"\s*-\s*", " ", h1))
            listing.make = listing.make or make
            listing.model = listing.model or model

        specs: dict[str, str] = {}
        for tr in doc.xpath('//div[contains(@class, "listing_detail_wrap")]//tr[count(td)>=2]'):
            k = clean_text(" ".join(tr.xpath("./td[1]//text()")))
            v = clean_text(" ".join(tr.xpath("./td[2]//text()")))
            if k and v and v not in (".", "-", "--", "N/A"):
                specs[k] = v

        listing.specs = specs
        listing.year = listing.year or parse_year_from_text(specs.get("Registration Year"))
        listing.fuel_type = listing.fuel_type or specs.get("Fuel Type") or None
        listing.kms = listing.kms or parse_int(specs.get("KM Driven"))
        listing.transmission = listing.transmission or specs.get("Transmission") or None

        own_raw = specs.get("No.of Owner") or specs.get("No. of Owner")
        if own_raw:
            listing.ownership = own_raw
            listing.owner_number = parse_owner_number(own_raw)

        ins_type = specs.get("Insurance Type")
        ins_val = specs.get("Insurance Validity")
        if ins_type:
            listing.insurance_type = ins_type
        if ins_val:
            listing.insurance_validity = ins_val
        rto = specs.get("RTO")
        if rto:
            listing.rto = rto

        # Primary price sits before "Similar Cars" section
        if not listing.price_inr:
            price_txt = first_text(doc, '(//*[contains(text(), "₹")])[1]')
            m_price = re.search(r"₹\s*[\d,]+", price_txt)
            if m_price:
                listing.price_raw = m_price.group(0)
                listing.price_inr = parse_price_inr(m_price.group(0))

        # Gallery images from main slider (exclude Similar Cars thumbnails at bottom)
        imgs = [
            urljoin(self.base_url + "/", src)
            for src in doc.xpath(
                '//img[contains(@src, "media/uploads/product") '
                'and not(preceding::*[self::h1 or self::h2 or self::h3 or self::h4 or self::h5 or self::div or self::p]'
                '[contains(normalize-space(.), "Similar Cars")])]/@src'
            )
            if clean_text(src)
        ]
        if imgs:
            gallery = dedupe_preserve_order(imgs)
            listing.gallery_images = gallery
            listing.image_url = listing.image_url or gallery[0]

        tel = first_text(doc, '//a[starts-with(@href, "tel:")]/@href')
        if tel.startswith("tel:"):
            listing.contact_phone = tel.removeprefix("tel:").strip()
        wa = first_text(doc, '//a[contains(@href, "wa.me/")]/@href')
        if wa:
            listing.whatsapp_url = wa


Scraper = CherishCarsScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
