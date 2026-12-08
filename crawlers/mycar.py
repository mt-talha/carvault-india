"""MyCar (Lucknow, Uttar Pradesh) crawler module."""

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
)


class MyCarScraper(BaseDealerScraper):
    """Adapter for MyCar Lucknow (`/collections` paginated SSR + `/collections/<id>`)."""

    source_name = "mycar"
    dealer_name = "MyCar"
    city_region = "Lucknow, Uttar Pradesh"
    base_url = "https://mycar.ind.in"
    default_delay = 0.25
    detail_workers = 6

    def _extract_cards(self, html_text: str) -> list[CarListing]:
        doc = lxml_html.fromstring(html_text)
        cards: list[CarListing] = []
        for link in doc.xpath('//a[starts-with(@href, "/collections/")]'):
            href = clean_text(link.get("href"))
            m_id = re.match(r"^/collections/(\d+)$", href)
            if not m_id:
                continue
            lid = m_id.group(1)
            url = urljoin(self.base_url, href)

            card = link.getparent()
            text = clean_text(" ".join(card.xpath(".//text()"))) if card is not None else ""
            aria = clean_text(link.get("aria-label"))
            title = re.sub(r"^View details for\s+", "", aria, flags=re.I).strip()
            if not title and card is not None:
                title = first_text(card, ".//h3") or first_text(card, ".//h2")
            title = clean_text(title) or f"Car {lid}"

            price_m = re.search(r"₹\s*[\d,]+(?:\.\d+)?\s*(?:L|Lakhs?|Cr|Crores?)?", text, re.I)
            price_raw = price_m.group(0) if price_m else ""
            kms_m = re.search(r"Kms\s*([\d,]+)", text, re.I)
            kms = parse_int(kms_m.group(1)) if kms_m else None
            reg_m = re.search(r"Registered\s*((?:\d{1,2}/)?(?:199\d|20[0-3]\d))", text, re.I)
            year = parse_year_from_text(reg_m.group(1) if reg_m else text)
            fuel_m = re.search(r"Fuel\s*(Petrol|Diesel|Electric|CNG|Hybrid)", text, re.I)
            fuel = fuel_m.group(1).title() if fuel_m else None
            body_m = re.search(r"Body Type\s*([A-Za-z /-]+?)(?=\s+Reg\.?\s*No\.?|\s+₹)", text, re.I)
            body_type = clean_text(body_m.group(1)) if body_m else None
            regno_m = re.search(r"Reg\.?\s*No\.?\s*([A-Z]{2}\d{1,2}[A-Z]{1,3}\d{3,4})", text, re.I)
            reg_no = regno_m.group(1).upper() if regno_m else None

            img = first_text(card, ".//img/@src") if card is not None else ""
            make, model = infer_make_model(title)

            cards.append(
                CarListing(
                    source=self.source_name,
                    segment="all",
                    listing_id=lid,
                    url=url,
                    title=title,
                    make=make,
                    model=model,
                    year=year,
                    kms=kms,
                    fuel_type=fuel,
                    body_type=body_type,
                    registration_number=reg_no,
                    rto=reg_no[:4] if reg_no else None,
                    price_inr=parse_price_inr(price_raw),
                    price_raw=price_raw or None,
                    status="Available",
                    location=self.city_region,
                    image_url=urljoin(self.base_url, img) if img and not img.startswith("http") else (img or None),
                    raw_card={"text": text[:240]},
                )
            )
        return cards

    def iter_listing_pages(self) -> list[CarListing]:
        seen: set[str] = set()
        results: list[CarListing] = []
        page = 1
        while page <= 200:
            if self.stop_event.is_set():
                raise InterruptedError("Shutdown requested")
            resp = self.request("GET", urljoin(self.base_url, "/collections"), params={"page": page})
            page_cards = self._extract_cards(resp.text)
            if not page_cards:
                break
            new_count = 0
            for item in page_cards:
                if item.listing_id not in seen:
                    seen.add(item.listing_id)
                    results.append(item)
                    new_count += 1
            if new_count == 0:
                break
            page += 1
        return results

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        doc = lxml_html.fromstring(html_text)
        specs: dict[str, str] = {}
        for row in doc.xpath('//div[contains(@class, "justify-between") and count(./div)=2]'):
            k = clean_text(" ".join(row.xpath("./div[1]//text()")))
            v = clean_text(" ".join(row.xpath("./div[2]//text()")))
            if k and v and len(k) < 40 and len(v) < 120:
                specs[k] = v

        if specs:
            listing.specs = specs

        reg_no = specs.get("Registration No.")
        if reg_no:
            listing.registration_number = reg_no.upper()
            listing.rto = listing.rto or reg_no[:4].upper()

        mfr = specs.get("Manufacturer")
        mdl = specs.get("Model")
        if mfr or mdl:
            inf_make, inf_model = infer_make_model(f"{mfr or ''} {mdl or ''}")
            listing.make = listing.make or inf_make or mfr
            listing.model = listing.model or inf_model or mdl

        raw_yr = specs.get("Year")
        if raw_yr:
            listing.make_month_year = raw_yr
            listing.year = listing.year or parse_year_from_text(raw_yr)

        if specs.get("Fuel Type"):
            listing.fuel_type = listing.fuel_type or specs["Fuel Type"].title()
        if specs.get("Color"):
            listing.color = specs["Color"].title()
        if specs.get("Owners"):
            listing.owner_number = parse_owner_number(specs["Owners"])
            listing.ownership = f"{listing.owner_number} Owner" if listing.owner_number else specs["Owners"]

        # Ignore generic Vahan "RIGID (PASSENGER CAR)" if card already gave Sedan/SUV/Hatchback
        det_body = specs.get("Body Type")
        if det_body and "rigid" not in det_body.lower() and not listing.body_type:
            listing.body_type = det_body

        body_text = clean_text(" ".join(doc.xpath("//body//text()")))
        if not listing.kms:
            m_odo = re.search(r"Odometer\s*([\d,]+)\s*km", body_text, re.I)
            if m_odo:
                listing.kms = parse_int(m_odo.group(1))
        if not listing.price_inr:
            m_p = re.search(r"Asking Price\s*(₹\s*[\d,]+)", body_text, re.I)
            if m_p:
                listing.price_raw = m_p.group(1)
                listing.price_inr = parse_price_inr(m_p.group(1))

        gallery = [
            src
            for src in doc.xpath('//img[contains(@src, "supabase.co/storage")]/@src')
            if clean_text(src)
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


Scraper = MyCarScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
