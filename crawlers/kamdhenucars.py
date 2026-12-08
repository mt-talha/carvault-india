"""Kamdhenu Cars (Ahmedabad, Gujarat) crawler module."""

from __future__ import annotations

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


class KamdhenuScraper(BaseDealerScraper):
    """Adapter for Kamdhenu Cars (Laravel + keyset last_id AJAX pagination)."""

    source_name = "kamdhenucars"
    dealer_name = "Kamdhenu Cars"
    city_region = "Ahmedabad, Gujarat"
    base_url = "https://kamdhenucars.com"
    default_delay = 0.25
    detail_workers = 6

    SEGMENTS = (
        ("used", "/buy-used-car-list", "/cars/search"),
        ("premium", "/buy-premium-car-list", "/buy-premium-car-list/search"),
    )

    def _extract_cards(self, html_text: str, segment: str) -> list[CarListing]:
        doc = lxml_html.fromstring(html_text)
        cards: list[CarListing] = []
        for box in doc.xpath(f'//div[{xpath_class("car-info-box")}]'):
            listing_id = clean_text(box.get("data-car-index"))
            brand_id = clean_text(box.get("data-brand-index")) or None
            href = first_text(box, f'.//div[{xpath_class("img-area")}]//a/@href')
            if not href:
                href = first_text(box, f'.//h3[{xpath_class("title")}]/ancestor::a[1]/@href')
            url = urljoin(self.base_url, href)
            title = (
                first_text(box, f'.//h3[{xpath_class("title")}]/@title')
                or first_text(box, f'.//h3[{xpath_class("title")}]')
            )
            price_raw = first_text(box, f'.//p[{xpath_class("price")}]')
            emi_raw = first_text(box, f'.//span[{xpath_class("emiprice")}]')
            year = parse_year_from_text(
                first_text(
                    box,
                    f'.//ul[{xpath_class("ne-description")}]//li[{xpath_class("model")}]//span[{xpath_class("val")}]',
                )
            )
            kms = parse_int(
                first_text(
                    box,
                    f'.//ul[{xpath_class("ne-description")}]//li[{xpath_class("kms")}]//span[{xpath_class("val")}]',
                )
            )
            fuel = first_text(
                box,
                f'.//ul[{xpath_class("ne-description")}]//li[{xpath_class("fueltype")}]//span[{xpath_class("val")}]',
            ) or None
            reg_state = first_text(
                box,
                f'.//ul[{xpath_class("ne-description")}]//li[{xpath_class("regstate")}]//span[{xpath_class("val")}]',
            ) or None
            badge = first_text(box, f'.//div[{xpath_class("car_status")}]')
            status = badge if badge else "Available"
            img = first_text(box, f'.//div[{xpath_class("img-area")}]//img/@src') or None
            whatsapp_url = first_text(box, f'.//a[{xpath_class("whats-app")}]/@href') or None
            call_href = first_text(box, f'.//a[{xpath_class("call")}]/@href')
            phone = call_href.removeprefix("tel:") if call_href.startswith("tel:") else None

            if not listing_id:
                listing_id = url.rstrip("/").split("-")[-1]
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
                    emi_inr=parse_int(emi_raw),
                    year=year,
                    kms=kms,
                    fuel_type=fuel,
                    location=reg_state or self.city_region,
                    brand_id=brand_id,
                    status=status,
                    contact_phone=phone,
                    whatsapp_url=whatsapp_url,
                    image_url=urljoin(self.base_url, img) if img else None,
                    raw_card={"emi_raw": emi_raw or None, "reg_state": reg_state, "brand_id": brand_id},
                )
            )
        return cards

    def _crawl_segment(self, segment: str, list_path: str, search_path: str) -> list[CarListing]:
        list_url = urljoin(self.base_url, list_path)
        search_url = urljoin(self.base_url, search_path)

        boot_resp = self.request("GET", list_url)
        boot_doc = lxml_html.fromstring(boot_resp.text)
        csrf_token = first_text(boot_doc, '//meta[@name="csrf-token"]/@content')

        def hidden_val(elem_id: str) -> str:
            return first_text(boot_doc, f'//input[@id="{elem_id}"]/@value')

        view_options = boot_doc.xpath(f'//select[{xpath_class("sel-view")}]/option/@value')
        page_size = view_options[-1] if view_options else "12"

        collected: list[CarListing] = []
        seen_ids: set[str] = set()
        for item in self._extract_cards(boot_resp.text, segment):
            if item.listing_id not in seen_ids:
                seen_ids.add(item.listing_id)
                collected.append(item)
        if not collected:
            return collected

        last_id = collected[-1].listing_id
        base_form = {
            "keyword": "",
            "brands": "",
            "fuelids": "",
            "transids": "",
            "bodyids": "",
            "sortby": "desc",
            "view": page_size,
            "minimum_price": hidden_val("hidden_minimum_price"),
            "maximum_price": hidden_val("hidden_maximum_price"),
            "minimum_year": hidden_val("hidden_minimum_year"),
            "maximum_year": hidden_val("hidden_maximum_year"),
            "minimum_km": hidden_val("hidden_minimum_km"),
            "maximum_km": hidden_val("hidden_maximum_km"),
            "ownids": "",
        }

        for _ in range(500):
            payload = dict(base_form, last_id=last_id)
            resp = self.request(
                "POST",
                search_url,
                data=payload,
                headers={
                    "X-CSRF-TOKEN": csrf_token,
                    "X-Requested-With": "XMLHttpRequest",
                    "Referer": list_url,
                },
            )
            data = resp.json()
            if str(data.get("status")) != "200" or not data.get("data"):
                break

            batch = self._extract_cards(data["data"], segment)
            if not batch:
                break

            new_items = [c for c in batch if c.listing_id not in seen_ids]
            if not new_items:
                break
            collected.extend(new_items)
            seen_ids.update(c.listing_id for c in new_items)
            last_id = batch[-1].listing_id

            if int(data.get("countresult", 0)) < int(page_size):
                break

        return collected

    def iter_listing_pages(self) -> list[CarListing]:
        seen: set[str] = set()
        results: list[CarListing] = []
        for segment, list_path, search_path in self.SEGMENTS:
            for item in self._crawl_segment(segment, list_path, search_path):
                if item.listing_id not in seen:
                    seen.add(item.listing_id)
                    results.append(item)
        return results

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        doc = lxml_html.fromstring(html_text)
        specs: dict[str, str] = {}

        spec_nodes = doc.xpath(
            f'//div[{xpath_class("car-details")}]//div[{xpath_class("box")}]'
            f' | //div[{xpath_class("overview_box")}]//div[{xpath_class("inner-box")}]'
        )
        for box in spec_nodes:
            label = first_text(box, "./span[1]")
            val = first_text(box, "./strong")
            if label and val:
                specs[label] = val

        listing.specs = specs
        if specs.get("Make"):
            listing.make = specs["Make"]
        if specs.get("Model"):
            listing.model = specs["Model"]
        if specs.get("Make Year"):
            listing.make_month_year = specs["Make Year"]
            listing.year = listing.year or parse_year_from_text(specs["Make Year"])
        if specs.get("Transmission"):
            listing.transmission = specs["Transmission"]
        if specs.get("Body Type"):
            listing.body_type = specs["Body Type"]
        if specs.get("Ownership"):
            listing.ownership = specs["Ownership"]
            listing.owner_number = parse_owner_number(specs["Ownership"])
        if specs.get("Color"):
            listing.color = specs["Color"]
        if specs.get("RTO"):
            listing.rto = specs["RTO"]
        if specs.get("Insurance Type"):
            listing.insurance_type = specs["Insurance Type"]
        if specs.get("Insurance Valid Till"):
            listing.insurance_validity = specs["Insurance Valid Till"]

        reg_price = parse_price_inr(
            first_text(doc, f'//div[{xpath_class("km-assured-area")}]//div[{xpath_class("reg-price")}]//strong')
        )
        if listing.price_inr is None and reg_price is not None:
            listing.price_inr = reg_price
        listing.market_price_inr = parse_price_inr(
            first_text(doc, f'//div[{xpath_class("km-assured-area")}]//div[{xpath_class("market-price")}]//strong')
        )
        listing.savings_inr = parse_price_inr(
            first_text(doc, f'//div[{xpath_class("km-assured-area")}]//div[{xpath_class("title")}]//p[{xpath_class("price")}]//strong')
        )
        emi_detail = parse_int(first_text(doc, f'//span[{xpath_class("emiprice")}]'))
        if emi_detail is not None and listing.emi_inr is None:
            listing.emi_inr = emi_detail

        if doc.xpath(f'//div[{xpath_class("certified_btn")}]'):
            listing.is_certified = True

        benefits = [
            clean_text(" ".join(li.xpath(".//text()")))
            for li in doc.xpath(f'//div[{xpath_class("km-assured-benefit-area")}]//div[{xpath_class("benefit-list")}]//li')
        ]
        listing.benefits = dedupe_preserve_order(benefits)

        gallery = doc.xpath(f'//div[{xpath_class("model-gallery-image")}]//img/@src')
        listing.gallery_images = dedupe_preserve_order(
            [urljoin(self.base_url, g) for g in gallery]
        )


Scraper = KamdhenuScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
