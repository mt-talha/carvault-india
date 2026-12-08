"""New Fair Deal Car Bazar (Gurgaon, Haryana) crawler module."""

from __future__ import annotations

import json
import re
import threading
from typing import Any

from crawlers.base import (
    BaseDealerScraper,
    CarListing,
    clean_text,
    dedupe_preserve_order,
    infer_make_model,
    parse_year_from_text,
    run_module_cli,
)


def _walk_product_lists(obj: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        if "productsWithMetaData" in obj and isinstance(obj["productsWithMetaData"], dict):
            lst = obj["productsWithMetaData"].get("list")
            if isinstance(lst, list):
                found.extend([x for x in lst if isinstance(x, dict)])
        for val in obj.values():
            found.extend(_walk_product_lists(val))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(_walk_product_lists(item))
    return found


class NewFairDealScraper(BaseDealerScraper):
    """Adapter for New Fair Deal Car Bazar Gurgaon (Wix Store `wix-warmup-data`)."""

    source_name = "newfairdealcarbazar"
    dealer_name = "New Fair Deal Car Bazar"
    city_region = "Gurgaon, Haryana"
    base_url = "https://www.newfairdealcarbazar.com"
    default_delay = 0.25
    detail_workers = 1
    requires_detail_fetch = False

    def __init__(
        self,
        delay: float | None = None,
        timeout: float = 25.0,
        stop_event: threading.Event | None = None,
    ) -> None:
        super().__init__(delay=delay, timeout=timeout, stop_event=stop_event)

    def _parse_product(self, prod: dict[str, Any]) -> CarListing | None:
        lid = clean_text(str(prod.get("id") or ""))
        name = clean_text(prod.get("name"))
        url_part = clean_text(prod.get("urlPart"))
        if not lid or not name or not url_part:
            return None

        raw_price = prod.get("price")
        price_inr = round(float(raw_price)) if raw_price not in (None, "", 0) else None
        cmp_price = prod.get("comparePrice")
        market_price_inr = round(float(cmp_price)) if cmp_price not in (None, "", 0) else None
        savings_inr = (
            market_price_inr - price_inr
            if market_price_inr and price_inr and market_price_inr > price_inr
            else None
        )

        # Normalize common showroom typos and model-only titles in Wix store
        norm_title = re.sub(r"\bAULTO\b", "ALTO", name, flags=re.I)
        norm_title = re.sub(r"\bBROI\b", "BRIO", norm_title, flags=re.I)
        norm_title = re.sub(r"\bSPRESSO\b", "S-PRESSO", norm_title, flags=re.I)
        norm_title = re.sub(r"\bGRAND MAGNA I10\b", "GRAND I10 MAGNA", norm_title, flags=re.I)
        low = norm_title.lower()
        if any(k in low for k in ("baleno", "alto", "s-presso", "s-cross", "swift", "wagon")):
            if "maruti" not in low:
                norm_title = f"Maruti Suzuki {norm_title}"
        elif any(k in low for k in ("i10", "i20", "santro")):
            if "hyundai" not in low:
                norm_title = f"Hyundai {norm_title}"
        elif any(k in low for k in ("amaze", "brio", "city")):
            if "honda" not in low:
                norm_title = f"Honda {norm_title}"
        make, model = infer_make_model(norm_title)

        imgs = [
            clean_text(m.get("fullUrl"))
            for m in (prod.get("media") or [])
            if isinstance(m, dict) and clean_text(m.get("fullUrl"))
        ]
        gallery = dedupe_preserve_order(imgs)
        in_stock = prod.get("isInStock", True)

        return CarListing(
            source=self.source_name,
            segment="all",
            listing_id=lid,
            url=f"{self.base_url}/product-page/{url_part}",
            title=norm_title,
            make=make,
            model=model,
            year=parse_year_from_text(norm_title),
            kms=None,
            fuel_type=None,
            price_inr=price_inr,
            price_raw=clean_text(prod.get("formattedPrice")) or (str(price_inr) if price_inr else None),
            market_price_inr=market_price_inr,
            savings_inr=savings_inr,
            status="Available" if in_stock else "Sold",
            location=self.city_region,
            image_url=gallery[0] if gallery else None,
            gallery_images=gallery,
            raw_card={"urlPart": url_part, "ribbon": prod.get("ribbon")},
        )

    def iter_listing_pages(self) -> list[CarListing]:
        if self.stop_event.is_set():
            raise InterruptedError("Shutdown requested")
        resp = self.request("GET", f"{self.base_url}/shop")
        m = re.search(r'<script[^>]+id="wix-warmup-data"[^>]*>(.*?)</script>', resp.text, re.S)
        if not m:
            return []
        warmup = json.loads(m.group(1))
        products = _walk_product_lists(warmup.get("appsWarmupData") or warmup)

        seen: set[str] = set()
        results: list[CarListing] = []
        for prod in products:
            item = self._parse_product(prod)
            if item and item.listing_id not in seen:
                seen.add(item.listing_id)
                results.append(item)
        return results

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        pass


Scraper = NewFairDealScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
