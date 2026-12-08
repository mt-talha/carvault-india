"""Luxury Motorz (Bengaluru, Karnataka) crawler module."""

from __future__ import annotations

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
    parse_owner_number,
    parse_price_inr,
    parse_year_from_text,
    run_module_cli,
    xpath_class,
)


class LuxuryMotorzScraper(BaseDealerScraper):
    """Adapter for Luxury Motorz Bengaluru (SSR `.listing-item` inventory)."""

    source_name = "luxurymotorz"
    dealer_name = "Luxury Motorz"
    city_region = "Bengaluru, Karnataka"
    base_url = "https://www.luxurymotorz.com"
    default_delay = 0.25
    detail_workers = 6

    def iter_listing_pages(self) -> list[CarListing]:
        resp = self.request("GET", self.base_url + "/")
        doc = lxml_html.fromstring(resp.text)
        collected: list[CarListing] = []
        seen_ids: set[str] = set()

        for item in doc.xpath(f'//div[{xpath_class("listing-item")}]'):
            href = first_text(item, './/a[contains(@href, "/car-description/")]/@href')
            if not href:
                continue
            url = urljoin(self.base_url, href)
            m_id = re.search(r"/car-description/(\d+)/", url)
            listing_id = m_id.group(1) if m_id else url.rstrip("/").split("/")[-1]
            if listing_id in seen_ids:
                continue
            seen_ids.add(listing_id)

            title = first_text(item, f'.//span[{xpath_class("cntnt-grp")}]//h6')
            price_el = item.xpath(f'.//span[{xpath_class("total_price")}]')
            price_raw = first_text(item, f'.//span[{xpath_class("total_price")}]')
            sell_amount = price_el[0].get("sellamount") if price_el else None
            price_inr = parse_int(sell_amount) or parse_price_inr(price_raw)
            market_raw = first_text(item, f'.//div[{xpath_class("price-latest")}]//del')
            emi_raw = first_text(item, f'.//span[{xpath_class("emiprice")}]//span')
            img = first_text(item, f'.//div[{xpath_class("img-grp")}]//img/@src') or None

            vals = [
                clean_text(" ".join(v.xpath(".//text()")))
                for v in item.xpath(f'.//ul[{xpath_class("list-items")}]//span[{xpath_class("val")}]')
            ]
            year = parse_year_from_text(vals[0]) if len(vals) > 0 else None
            kms = parse_int(vals[1]) if len(vals) > 1 else None
            fuel = vals[2].title() if len(vals) > 2 and vals[2] else None
            owner_num = parse_owner_number(vals[3]) if len(vals) > 3 else None
            trans_raw = vals[4] if len(vals) > 4 else ""
            transmission = "Automatic" if "auto" in trans_raw.lower() else (trans_raw.title() if trans_raw else None)
            insurance_type = vals[5] if len(vals) > 5 and vals[5] else None

            make, model = infer_make_model(title)
            collected.append(
                CarListing(
                    source=self.source_name,
                    segment="all",
                    listing_id=listing_id,
                    url=url,
                    title=title,
                    make=make,
                    model=model,
                    price_inr=price_inr,
                    price_raw=price_raw or None,
                    market_price_inr=parse_price_inr(market_raw),
                    emi_inr=parse_int(emi_raw),
                    year=year,
                    kms=kms,
                    fuel_type=fuel,
                    transmission=transmission,
                    owner_number=owner_num,
                    ownership=vals[3] if len(vals) > 3 else None,
                    insurance_type=insurance_type,
                    location=self.city_region,
                    image_url=urljoin(self.base_url, img) if img else None,
                    raw_card={"vals": vals},
                )
            )
        return collected

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        doc = lxml_html.fromstring(html_text)
        specs: dict[str, str] = {}
        for li in doc.xpath(f'//ul[{xpath_class("product-details")}]/li'):
            k = first_text(li, f'.//span[{xpath_class("key")}]')
            v = first_text(li, f'.//span[{xpath_class("val")}]')
            if k and v:
                specs[k] = v

        listing.specs = specs
        listing.rto = specs.get("STATE")
        listing.color = specs.get("COLOUR")
        listing.insurance_type = listing.insurance_type or specs.get("INSURANCE")
        listing.kms = listing.kms or parse_int(specs.get("KM DRIVEN"))
        listing.year = listing.year or parse_year_from_text(specs.get("YEAR"))
        if specs.get("OWNER'S"):
            listing.ownership = specs["OWNER'S"]
            listing.owner_number = parse_owner_number(specs["OWNER'S"])

        highlights = first_text(doc, f'//div[{xpath_class("highlights")}]')
        if highlights:
            listing.description = re.sub(r"^HIGHLIGHTS\s*", "", highlights, flags=re.I).strip()

        gallery = doc.xpath('//img[contains(@src, "car_varient") or contains(@src, "car_gallery")]/@src')
        listing.gallery_images = dedupe_preserve_order(
            [urljoin(self.base_url, g) for g in gallery]
        )

    def enrich_listing(self, listing: CarListing) -> CarListing:
        """Keep rich card data if the detail page hits the site's /404/ redirect loop."""
        try:
            return super().enrich_listing(listing)
        except httpx.TooManyRedirects:
            self.log.warning(
                "Detail page for %s (%s) hit redirect loop; keeping card data",
                listing.listing_id,
                listing.url,
            )
            return listing


Scraper = LuxuryMotorzScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
