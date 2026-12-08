"""Jolly Motors (Ahmedabad, Gujarat) crawler module."""

from __future__ import annotations

import json
import re
import urllib.parse
from typing import Any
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


class JollyMotorsScraper(BaseDealerScraper):
    """Adapter for Jolly Motors (SocialEngine Sesproduct + widget POST pagination).

    Defaults to `default_delay = 1.0` and `detail_workers = 1`.
    """

    source_name = "jollymotors"
    dealer_name = "Jolly Motors"
    city_region = "Ahmedabad, Gujarat"
    base_url = "https://www.jollymotors.in"
    default_delay = 1.0
    detail_workers = 1

    def _extract_cards(self, html_text: str) -> list[CarListing]:
        doc = lxml_html.fromstring(html_text)
        cards: list[CarListing] = []
        for card in doc.xpath(f'//div[{xpath_class("sesproduct_grid")}]'):
            href = first_text(card, f'.//div[{xpath_class("sesproduct_grid_info_title")}]//a/@href')
            if not href:
                href = first_text(card, './/a[contains(@href, "/stores/product/")]/@href')
            if not href:
                continue
            url = urljoin(self.base_url, href)
            listing_id = url.rstrip("/").split("/")[-1]
            title = (
                first_text(card, f'.//div[{xpath_class("sesproduct_grid_info_title")}]//a/@title')
                or first_text(card, f'.//div[{xpath_class("sesproduct_grid_info_title")}]//a')
            )
            price_raw = first_text(
                card,
                f'.//div[{xpath_class("sesproduct_price")}]//span[{xpath_class("current_value")}]',
            )
            img = first_text(card, f'.//a[{xpath_class("sesproduct_thumb_img")}]//img/@src') or None
            badge = first_text(card, f'.//div[{xpath_class("jm_badge")}]')
            status = badge if badge else "Available"
            is_certified = status.lower() == "certified"
            location = first_text(card, f'.//div[{xpath_class("_location")}]') or self.city_region

            year: int | None = None
            kms: int | None = None
            fuel: str | None = None
            transmission: str | None = None
            short_spans = [
                clean_text(" ".join(sp.xpath(".//text()")))
                for sp in card.xpath(f'.//div[{xpath_class("_shortinfo")}]//span')
            ]
            for val in short_spans:
                if not val:
                    continue
                if re.fullmatch(r"(199\d|20[0-3]\d)", val):
                    year = int(val)
                elif "km" in val.lower():
                    kms = parse_int(val)
                elif any(t in val.lower() for t in ("manual", "automatic", "amt", "cvt", "dct", "imt")):
                    transmission = val
                elif any(f in val.lower() for f in ("petrol", "diesel", "cng", "electric", "hybrid", "lpg")):
                    fuel = val
                elif transmission is None and fuel is not None:
                    transmission = val

            if year is None:
                year = parse_year_from_text(title)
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
                    location=location,
                    status=status,
                    is_certified=is_certified,
                    image_url=urljoin(self.base_url, img) if img else None,
                    raw_card={"short_info": short_spans, "badge": badge or None},
                )
            )
        return cards

    def _build_widget_form(self, params: dict[str, Any], page_num: int, identity: str) -> bytes:
        pairs: list[tuple[str, str]] = [
            ("format", "html"),
            ("page", str(page_num)),
            ("is_ajax", "1"),
            ("is_search", "0"),
            ("view_more", "1"),
            ("searchParams", ""),
            ("identity", identity),
            ("type", "grid"),
            ("identityObject", ""),
        ]
        for key, val in params.items():
            if isinstance(val, list):
                for item in val:
                    pairs.append((f"params[{key}][]", str(item)))
            elif val is not None:
                pairs.append((f"params[{key}]", str(val)))
            else:
                pairs.append((f"params[{key}]", ""))
        return urllib.parse.urlencode(pairs).encode("utf-8")

    def iter_listing_pages(self) -> list[CarListing]:
        browse_url = urljoin(self.base_url, "/stores/products/browse")
        boot_resp = self.request("GET", browse_url)
        boot_doc = lxml_html.fromstring(boot_resp.text)

        id_match = re.search(r"var\s+params(\d+)\s*=\s*(\{.*?\});", boot_resp.text)
        if not id_match:
            raise RuntimeError("Could not locate Jolly Motors widget params")
        identity = id_match.group(1)
        params = json.loads(id_match.group(2))

        total_count = parse_int(first_text(boot_doc, '//span[@id="total_item_count_sesproduct"]'))
        collected: list[CarListing] = []
        seen_ids: set[str] = set()
        for item in self._extract_cards(boot_resp.text):
            if item.listing_id not in seen_ids:
                seen_ids.add(item.listing_id)
                collected.append(item)

        widget_url = urljoin(
            self.base_url,
            "/widget/index/mod/sesproduct/name/browse-products/openTab/",
        )
        page_num = 2
        while page_num <= 200:
            if total_count is not None and len(seen_ids) >= total_count:
                break

            body = self._build_widget_form(params, page_num, identity)
            resp = self.request(
                "POST",
                widget_url,
                content=body,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "X-Requested-With": "XMLHttpRequest",
                    "Referer": browse_url,
                },
            )
            batch = self._extract_cards(resp.text)
            new_items = [c for c in batch if c.listing_id not in seen_ids]
            if not new_items:
                break
            collected.extend(new_items)
            seen_ids.update(c.listing_id for c in new_items)

            if f"view_more_{identity}').style.display = \"none\"" in resp.text:
                break
            page_num += 1

        return collected

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        doc = lxml_html.fromstring(html_text)
        specs: dict[str, str] = {}
        features: dict[str, str] = {}

        for section in doc.xpath(
            f'//div[{xpath_class("sesproduct_profile_fields")}]//div[{xpath_class("profile_fields")}]'
        ):
            heading = first_text(section, "./h4").lower()
            is_features = "feature" in heading
            for item in section.xpath(f'.//li[{xpath_class("sesbasic_list_customfield")}]'):
                label = first_text(item, f'.//span[{xpath_class("sesbasic_list_customfield_lable")}]').rstrip(":").strip()
                val = first_text(item, f'.//span[{xpath_class("sesbasic_list_customfield_value")}]')
                if not label or not val:
                    continue
                if is_features:
                    features[label] = val
                else:
                    specs[label] = val

        desc = first_text(doc, f'//div[{xpath_class("layout_sesproduct_product_description")}]//p')
        if desc:
            listing.description = desc
            specs["Description"] = desc

        listing.specs = specs
        listing.features = features
        listing.transmission = listing.transmission or specs.get("Transmission")
        listing.fuel_type = listing.fuel_type or specs.get("Fuel Type")
        listing.kms = listing.kms or parse_int(specs.get("KM Driven"))
        listing.ownership = specs.get("Number of Owners")
        listing.owner_number = parse_owner_number(listing.ownership)
        listing.color = specs.get("Colour") or specs.get("Color")
        listing.rto = specs.get("RTO")
        listing.insurance_type = specs.get("Insurance Type")
        listing.insurance_validity = specs.get("Insurance Validity")

        shortlisted = first_text(doc, f'//div[{xpath_class("_options")}]//span[contains(., "shortlisted")]')
        if shortlisted:
            listing.shortlisted_count = parse_int(shortlisted)
        video = first_text(doc, '//a[contains(@href, "youtube.com") or contains(@href, "youtu.be")]/@href')
        if video:
            listing.video_url = video
        wa = first_text(doc, '//a[contains(@href, "wa.me/")]/@href')
        if wa:
            listing.whatsapp_url = wa

        savings_text = first_text(doc, '//div[@id="savingsModal"]')
        if savings_text:
            avg_match = re.search(r"Average market price\s*₹?\s*([\d,]+)", savings_text, re.I)
            sav_match = re.search(
                r"(?:₹\s*([\d,]+)\s*Total Savings|Total Savings\s*₹?\s*([\d,]+))",
                savings_text,
                re.I,
            )
            if avg_match:
                listing.market_price_inr = parse_price_inr(avg_match.group(1))
            if sav_match:
                listing.savings_inr = parse_price_inr(sav_match.group(1) or sav_match.group(2))

        benefits_rows = [
            clean_text(" ".join(row.xpath(".//text()")))
            for row in doc.xpath('//div[@id="benefitsModal"]//li | //div[@id="benefitsModal"]//tr')
        ]
        if benefits_rows:
            listing.benefits = dedupe_preserve_order(benefits_rows)

        gallery = doc.xpath(f'//div[@id="lightgallery"]//div[{xpath_class("item")}]/@data-src')
        listing.gallery_images = dedupe_preserve_order(gallery)


Scraper = JollyMotorsScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
