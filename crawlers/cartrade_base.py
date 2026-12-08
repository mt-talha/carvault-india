"""Shared adapter for CarTrade Exchange white-label dealer portals.

Supports both CarTrade portal UI themes observed across Indian dealers:
  - Classic theme (`.blk_grid_new_virut` cards + `.car-overview` VDP)
    used by Navin Motors, Best Motors, and R K Motors Mumbai.
  - Bootstrap v3 theme (`.card` cards + `.vdp_wrapper` VDP)
    used by CarMax Surat.
"""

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
    xpath_class,
)


class CarTradeExchangeScraper(BaseDealerScraper):
    """Reusable CarTrade Exchange portal crawler parameterized by dealer metadata."""

    per_page = 20
    default_delay = 1.8
    detail_workers = 1
    rate_limit_group = "cartrade_exchange"

    def _extract_classic_cards(self, doc: lxml_html.HtmlElement) -> list[CarListing]:
        cards: list[CarListing] = []
        for box in doc.xpath(f'//div[{xpath_class("blk_grid_new_virut")}]'):
            href = first_text(box, f'.//h2[{xpath_class("h2heading")}]//a/@href')
            if not href:
                href = first_text(box, './/a[contains(@href, "/vdp/")]/@href')
            if not href:
                continue
            url = urljoin(self.base_url, href)
            listing_id = url.rstrip("/").split("/")[-1]
            title = first_text(box, f'.//h2[{xpath_class("h2heading")}]')
            price_raw = first_text(box, f'.//div[{xpath_class("cr_prc")}]')
            img = first_text(box, f'.//img[{xpath_class("blk_grid_Img")}]/@src') or None

            kms: int | None = None
            fuel: str | None = None
            year: int | None = None
            raw_pills: list[str] = []
            for li in box.xpath(f'.//div[{xpath_class("info_cr_new")}]//li'):
                text = clean_text(" ".join(li.xpath(".//text()")))
                if not text:
                    continue
                raw_pills.append(text)
                if "km" in text.lower():
                    kms = parse_int(text)
                elif re.fullmatch(r"(199\d|20[0-3]\d)", text):
                    year = int(text)
                else:
                    fuel = text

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
                    location=self.city_region,
                    image_url=urljoin(self.base_url, img) if img else None,
                    raw_card={"theme": "classic", "pills": raw_pills},
                )
            )
        return cards

    def _extract_bootstrap_cards(self, doc: lxml_html.HtmlElement) -> list[CarListing]:
        cards: list[CarListing] = []
        for box in doc.xpath(f'//div[{xpath_class("card")}][.//a[contains(@href, "/vdp/")]]'):
            href = first_text(box, './/a[contains(@href, "/vdp/")]/@href')
            if not href:
                continue
            url = urljoin(self.base_url, href)
            listing_id = url.rstrip("/").split("/")[-1]
            title = first_text(box, f'.//h5[{xpath_class("card-title")}]')
            price_raw = first_text(box, f'.//div[{xpath_class("price")}]')
            img = first_text(box, f'.//div[{xpath_class("img-wrapper")}]//img/@src') or None
            wa = first_text(box, './/a[contains(@href, "wa.me/")]/@href') or None
            tel = first_text(box, './/a[starts-with(@href, "tel:")]/@href')
            phone = tel.removeprefix("tel:") if tel.startswith("tel:") else None

            transmission: str | None = None
            fuel: str | None = None
            year: int | None = None
            kms: int | None = None
            raw_pills: list[str] = []
            for row in box.xpath(f'.//div[{xpath_class("card-details")}]//div[{xpath_class("d-flex")}]'):
                icon_cls = first_text(row, f'./div[{xpath_class("icon-card")}]/@class').lower()
                text = first_text(row, f'./div[{xpath_class("icon-text")}]')
                if not text:
                    continue
                raw_pills.append(text)
                if "trans-icon" in icon_cls:
                    transmission = text
                elif "fuel-icon" in icon_cls:
                    fuel = text
                elif "calender-icon" in icon_cls:
                    year = parse_year_from_text(text)
                elif "road-icon" in icon_cls:
                    kms = parse_int(text)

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
                    contact_phone=phone,
                    whatsapp_url=wa,
                    image_url=urljoin(self.base_url, img) if img else None,
                    raw_card={"theme": "bootstrap_v3", "pills": raw_pills},
                )
            )
        return cards

    def _extract_cards(self, html_text: str) -> list[CarListing]:
        doc = lxml_html.fromstring(html_text)
        classic = self._extract_classic_cards(doc)
        if classic:
            return classic
        return self._extract_bootstrap_cards(doc)

    def iter_listing_pages(self) -> list[CarListing]:
        list_url = urljoin(self.base_url, "/buy-used-cars")
        boot_resp = self.request("GET", list_url)

        token_match = re.search(r'var\s+global_token\s*=\s*"([^"]+)"', boot_resp.text)
        if not token_match:
            raise RuntimeError(f"Could not locate global_token on {list_url}")
        token = token_match.group(1)

        collected: list[CarListing] = []
        seen_ids: set[str] = set()
        for item in self._extract_cards(boot_resp.text):
            if item.listing_id not in seen_ids:
                seen_ids.add(item.listing_id)
                collected.append(item)

        total_match = re.search(
            r'(?:Total stock:\s*|total_stcks">\s*|of\s+)(\d+)(?:\s*records)?',
            boot_resp.text,
            re.I,
        )
        total_stock = int(total_match.group(1)) if total_match else None

        page_num = 2
        max_pages = 500
        while page_num <= max_pages:
            if total_stock is not None and len(seen_ids) >= total_stock:
                break

            resp = self.request(
                "POST",
                list_url,
                data={
                    "budget": "",
                    "year": "",
                    "kms": "",
                    "make": "",
                    "bs": "",
                    "fuel": "",
                    "tm": "",
                    "action": "send_data",
                    "pn": str(page_num),
                    "pc": "",
                    "token": token,
                },
                headers={"Referer": list_url},
            )
            payload = resp.json()
            token = payload.get("token", token)
            parts = payload.get("data", "").split("###")
            cards_html = parts[0].strip() if parts else ""
            if len(parts) >= 2 and parts[-1].strip().isdigit():
                total_stock = int(parts[-1].strip())
            if not cards_html:
                break

            batch = self._extract_cards(cards_html)
            new_items = [c for c in batch if c.listing_id not in seen_ids]
            if not new_items:
                break
            collected.extend(new_items)
            seen_ids.update(c.listing_id for c in new_items)

            if len(batch) < self.per_page:
                break
            page_num += 1

        return collected

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        doc = lxml_html.fromstring(html_text)
        specs: dict[str, str] = {}

        # Classic CarTrade VDP
        for row in doc.xpath(f'//div[{xpath_class("car-overview")}]//div[{xpath_class("overview-out")}]'):
            label = first_text(row, f'./div[{xpath_class("ov-title")}]')
            val = first_text(row, f'./div[{xpath_class("ov-det")}]')
            if label and val and val != "--":
                specs[label] = val
            elif label and not val and len(label) > 20:
                specs["Seller Note"] = label

        # Bootstrap v3 CarTrade VDP (`.vdp_wrapper article ul li`)
        if not specs:
            for li in doc.xpath(f'//section[{xpath_class("vdp_wrapper")}]//article//ul/li'):
                label = first_text(li, "./span[1]")
                val = first_text(li, "./strong[1]")
                if label and val and val != "--":
                    specs[label] = val
            note = first_text(
                doc,
                f'//section[{xpath_class("vdp_wrapper")}]//*[contains(text(),"Seller")]/following-sibling::*[1]',
            )
            if note and len(note) > 15:
                specs["Seller Note"] = note

        listing.specs = specs
        listing.transmission = listing.transmission or specs.get("Transmission")
        listing.year = listing.year or parse_year_from_text(
            specs.get("Manufacture Year") or specs.get("Model Year")
        )
        listing.kms = listing.kms or parse_int(specs.get("Kms Done") or specs.get("KMS Done"))
        listing.fuel_type = listing.fuel_type or specs.get("Fuel Type")
        listing.ownership = specs.get("Owner")
        listing.owner_number = parse_owner_number(listing.ownership)
        listing.color = specs.get("Color (Exterior, Interior)") or specs.get("Color")
        listing.insurance_type = specs.get("Insurance")
        listing.registration_type = specs.get("Registration type")
        listing.registration_number = specs.get("Registration Number")
        if listing.registration_number and not listing.rto:
            reg_clean = re.sub(r"[^A-Z0-9]", "", listing.registration_number.upper())
            m_rto = re.match(r"^([A-Z]{2}\d{1,2})", reg_clean)
            if m_rto and "NOTAVAILABLE" not in reg_clean:
                listing.rto = m_rto.group(1)
        listing.dealer_last_updated = specs.get("Last Updated On")
        listing.description = specs.get("Seller Note")
        listing.warranty = specs.get("Warranty")
        listing.modifications = specs.get("Modifications")

        phone_href = first_text(doc, '//a[starts-with(@href, "tel:")]/@href')
        if phone_href and not listing.contact_phone:
            listing.contact_phone = phone_href.removeprefix("tel:")

        gallery = doc.xpath(
            '//div[@id="slider"]//img/@src'
            ' | //div[@id="carousel1"]//img/@src'
            f' | //div[{xpath_class("carDetails_slider")}]//img/@src'
        )
        listing.gallery_images = dedupe_preserve_order(gallery)
