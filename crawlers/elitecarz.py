"""EliteCarz (Delhi NCR) crawler module."""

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


class EliteCarzScraper(BaseDealerScraper):
    """Adapter for EliteCarz Delhi NCR (Shopify `/products.json` + product detail specs)."""

    source_name = "elitecarz"
    dealer_name = "EliteCarz"
    city_region = "Delhi NCR"
    base_url = "https://elitecarz.in"
    default_delay = 0.25
    detail_workers = 6

    def iter_listing_pages(self) -> list[CarListing]:
        collected: list[CarListing] = []
        seen_ids: set[str] = set()
        page = 1
        while page <= 200:
            if self.stop_event.is_set():
                raise InterruptedError("Shutdown requested")
            resp = self.request(
                "GET",
                urljoin(self.base_url, "/products.json"),
                params={"limit": 250, "page": page},
            )
            products = resp.json().get("products") or []
            if not products:
                break
            for prod in products:
                lid = str(prod.get("id") or "")
                handle = clean_text(prod.get("handle"))
                title = clean_text(prod.get("title"))
                if not lid or not handle or not title or lid in seen_ids:
                    continue
                seen_ids.add(lid)

                variants = prod.get("variants") or []
                v0 = variants[0] if variants else {}
                raw_price = str(v0.get("price") or "")
                price_inr = round(float(raw_price)) if raw_price else None
                cmp_price = v0.get("compare_at_price")
                market_price_inr = round(float(cmp_price)) if cmp_price else None
                savings_inr = (
                    market_price_inr - price_inr
                    if market_price_inr and price_inr and market_price_inr > price_inr
                    else None
                )
                available = any(bool(v.get("available")) for v in variants) if variants else True

                imgs = [
                    clean_text(img.get("src"))
                    for img in (prod.get("images") or [])
                    if isinstance(img, dict) and clean_text(img.get("src"))
                ]
                gallery = dedupe_preserve_order(imgs)
                make, model = infer_make_model(title)
                year = parse_year_from_text(title)

                collected.append(
                    CarListing(
                        source=self.source_name,
                        segment="all",
                        listing_id=lid,
                        url=f"{self.base_url}/products/{handle}",
                        title=title,
                        make=make,
                        model=model,
                        year=year,
                        kms=None,
                        fuel_type=None,
                        price_inr=price_inr,
                        price_raw=raw_price or None,
                        market_price_inr=market_price_inr,
                        savings_inr=savings_inr,
                        status="Available" if available else "Sold",
                        location=self.city_region,
                        dealer_last_updated=clean_text(prod.get("updated_at")) or None,
                        image_url=gallery[0] if gallery else None,
                        gallery_images=gallery,
                        raw_card={"handle": handle, "tags": prod.get("tags") or []},
                    )
                )
            if len(products) < 250:
                break
            page += 1
        return collected

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        doc = lxml_html.fromstring(html_text)
        specs: dict[str, str] = {}
        for item in doc.xpath(f'//div[{xpath_class("pd-detail-item")}]'):
            label = first_text(item, f'.//div[{xpath_class("pd-detail-label")}]')
            val = first_text(item, f'.//div[{xpath_class("pd-detail-value")}]')
            if label and val:
                specs[label] = val

        listing.specs = specs
        listing.year = listing.year or parse_year_from_text(specs.get("Make Year") or specs.get("Registration Year"))
        listing.kms = listing.kms or parse_int(specs.get("Driven"))
        listing.fuel_type = listing.fuel_type or specs.get("Fuel") or None
        listing.transmission = listing.transmission or specs.get("Transmission") or None
        listing.rto = specs.get("RTO") or None
        listing.color = specs.get("Color") or None
        listing.insurance_type = specs.get("Insurance") or None

        own_raw = specs.get("Ownership")
        if own_raw:
            listing.ownership = own_raw
            listing.owner_number = parse_owner_number(own_raw)

        # Check EMI badge on page
        emi_txt = first_text(doc, '//*[contains(text(), "Starting EMI")]')
        if emi_txt:
            m_emi = re.search(r"₹\s*([\d,]+)", emi_txt)
            if m_emi:
                listing.emi_inr = parse_int(m_emi.group(1))

        # Special highlights / benefits
        benefits: list[str] = []
        for sp in doc.xpath(f'//div[{xpath_class("pd-special-item")}]'):
            txt = clean_text(" ".join(sp.xpath(".//text()")))
            if txt:
                benefits.append(txt)
        if benefits:
            listing.benefits = dedupe_preserve_order(benefits)

        # Contact phone if present in tel: link
        tel = first_text(doc, '//a[starts-with(@href, "tel:")]/@href')
        if tel.startswith("tel:"):
            listing.contact_phone = tel.removeprefix("tel:").strip()
        wa = first_text(doc, '//a[contains(@href, "wa.me/")]/@href')
        if wa:
            listing.whatsapp_url = wa


Scraper = EliteCarzScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
