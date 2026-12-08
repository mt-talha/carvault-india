"""CarWale (Pan-India platform across all Indian cities) crawler module."""

from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any
from urllib.parse import urljoin

from crawlers.base import (
    BaseDealerScraper,
    CarListing,
    clean_text,
    dedupe_preserve_order,
    parse_int,
    parse_owner_number,
    parse_price_inr,
    run_module_cli,
)

_BODY_STYLE_MAP: dict[str, str] = {
    "1": "Sedan",
    "2": "Coupe",
    "3": "Hatchback",
    "4": "Convertible",
    "5": "Station Wagon",
    "6": "SUV",
    "7": "Minivan",
    "8": "Pickup Truck",
    "9": "MUV",
    "10": "Sedan",
    "11": "SUV",
    "12": "SUV",
    "13": "SUV",
}

_RTO_PREFIX_RE = re.compile(r"^([A-Z]{2}\d{1,2}|\d{2}BH)")


def _parse_carwale_mileage_string(raw: str, is_electric: bool) -> dict[str, str]:
    """Extract ARAI, User Reported, and CarWale Tested figures from CarWale Mileage spec."""
    out: dict[str, str] = {}
    if not raw or is_electric:
        return out
    m_arai = re.search(r"ARAI:\s*([0-9]+(?:\.[0-9]+)?\s*(?:kmpl|km/kg|km/l))", raw, re.I)
    if m_arai:
        out["ARAI Mileage"] = clean_text(m_arai.group(1))
    m_user = re.search(r"User\s*Reported:\s*([0-9]+(?:\.[0-9]+)?\s*(?:kmpl|km/kg|km/l))", raw, re.I)
    if m_user:
        out["User Reported Mileage"] = clean_text(m_user.group(1))
    m_tested = re.search(r"CarWale\s*Tested:\s*([^|]+)", raw, re.I)
    if m_tested:
        out["CarWale Tested Mileage"] = clean_text(m_tested.group(1))
    return out


def _parse_carwale_emi(raw_val: Any, price_inr: int | None) -> int | None:
    """Parse CarWale EMI text/numeric fields (which can say e.g. '₹ 7.00 Lakh') and guard against unscaled lakh integers."""
    raw = str(raw_val or "").strip()
    if not raw:
        return None
    emi = parse_price_inr(raw) or parse_int(raw)
    if emi is None or emi <= 0:
        return None
    if price_inr and price_inr > 0:
        if emi < max(500, int(price_inr * 0.004)) or emi >= price_inr:
            return None
    elif emi < 500:
        return None
    return emi


class CarWaleScraper(BaseDealerScraper):
    """Adapter for CarWale's pan-India stock listing API + full VDP JSON API."""

    source_name = "carwale"
    dealer_name = "CarWale"
    city_region = "Pan-India (All Cities)"
    dealer_type = "platform"
    base_url = "https://www.carwale.com"
    stocks_api_url = "https://www.carwale.com/api/stocks/"
    detail_api_base = "https://www.carwale.com/api/used/v3/stocks/"
    default_delay = 0.03
    detail_workers = 16
    requires_detail_fetch = True

    DEFAULT_BUDGET_BUCKETS: tuple[str, ...] = (
        "0-2",
        "2-3",
        "3-4",
        "4-5",
        "5-6",
        "6-7",
        "7-8",
        "8-10",
        "10-12",
        "12-15",
        "15-20",
        "20-25",
        "25-35",
        "35-50",
        "50-99999",
    )

    _API_HEADERS = {
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.carwale.com/used/",
    }

    def __init__(
        self,
        delay: float | None = None,
        timeout: float = 25.0,
        stop_event: threading.Event | None = None,
        city_id: int = -1,
        max_pages: int | None = None,
        budget_buckets: tuple[str, ...] | None = None,
    ) -> None:
        super().__init__(delay=delay, timeout=timeout, stop_event=stop_event)
        self.city_id = city_id
        self.max_pages = max_pages
        self.budget_buckets = (
            self.DEFAULT_BUDGET_BUCKETS if budget_buckets is None else budget_buckets
        )

    @staticmethod
    def _normalize_fuel(fuel: str | None, additional_fuel: str | None = None) -> str | None:
        f = clean_text(fuel)
        af = clean_text(additional_fuel)
        low = f.lower()
        af_low = af.lower()
        if "electric" in low and "petrol" in low:
            return "Hybrid"
        if "hybrid" in low:
            return "Hybrid"
        if "cng" in low or "cng" in af_low:
            return "CNG"
        if "lpg" in low or "lpg" in af_low:
            return "LPG"
        if "electric" in low:
            return "Electric"
        if "diesel" in low:
            return "Diesel"
        if "petrol" in low:
            return "Petrol"
        return f or None

    def _parse_card(self, item: dict[str, Any]) -> CarListing | None:
        stock_id = clean_text(str(item.get("stockId") or ""))
        if not stock_id:
            return None

        rel_url = clean_text(item.get("url")) or f"/used/car/{stock_id}/"
        url = urljoin(self.base_url, rel_url)

        make = clean_text(item.get("makeName")) or None
        root_name = clean_text(item.get("rootName"))
        raw_model = re.sub(r"\s*\[[^\]]+\]", "", clean_text(item.get("modelName"))).strip()
        model = root_name or raw_model or None
        title = clean_text(item.get("carName")) or clean_text(f"{make or ''} {model or ''} {item.get('versionName') or ''}")

        price_inr = parse_int(str(item.get("priceNumeric") or "")) or parse_price_inr(item.get("price"))
        price_raw = clean_text(item.get("price")) or (str(price_inr) if price_inr else None)
        market_price_inr = parse_int(str(item.get("valuationPrice") or ""))
        if market_price_inr and price_inr and market_price_inr > price_inr:
            savings_inr = market_price_inr - price_inr
        else:
            savings_inr = None

        emi_inr = _parse_carwale_emi(item.get("emiText") or item.get("emiFormatted"), price_inr)

        booking_status = item.get("bookingStatus")
        is_certified = bool(item.get("isCertified"))
        if str(booking_status) in ("1", "2") or "booked" in clean_text(item.get("tagText")).lower():
            status = "Booked"
        elif is_certified:
            status = "Certified"
        else:
            status = "Available"

        area = clean_text(item.get("areaName"))
        city = clean_text(item.get("cityName"))
        if area and city and city.lower() not in area.lower():
            location: str | None = f"{area}, {city}"
        else:
            location = area or city or None

        gallery = dedupe_preserve_order(
            [clean_text(u) for u in (item.get("stockImages") or []) if clean_text(u)]
        )
        main_img = clean_text(item.get("imageUrl")) or (gallery[0] if gallery else None)
        if main_img and main_img not in gallery:
            gallery.insert(0, main_img)

        fuel_type = self._normalize_fuel(item.get("fuel"), item.get("additionalFuel"))
        body_type = _BODY_STYLE_MAP.get(str(item.get("bodyStyleId") or ""))

        specs = {
            k: str(v)
            for k, v in (
                ("Make", make),
                ("Model", model),
                ("Variant", clean_text(item.get("versionName")) or None),
                ("Make Year", item.get("makeYear")),
                ("Fuel Type", fuel_type),
                ("Transmission", clean_text(item.get("transmission")) or None),
                ("Body Type", body_type),
                ("Seller", clean_text(item.get("sellerName")) or None),
                ("Make Slug", clean_text(item.get("makeMaskingName")) or None),
                ("Model Slug", clean_text(item.get("rootMaskingName")) or None),
                ("Version ID", item.get("versionId")),
            )
            if v not in (None, "")
        }

        return CarListing(
            source=self.source_name,
            segment="certified" if is_certified else ("luxury" if item.get("isLuxuryCar") else "all"),
            listing_id=stock_id,
            url=url,
            title=title,
            make=make,
            model=model,
            year=parse_int(str(item.get("makeYear") or "")),
            kms=parse_int(str(item.get("kmNumeric") or item.get("km") or "")),
            fuel_type=fuel_type,
            transmission=clean_text(item.get("transmission")) or None,
            body_type=body_type,
            price_inr=price_inr,
            price_raw=price_raw,
            market_price_inr=market_price_inr,
            savings_inr=savings_inr,
            emi_inr=emi_inr,
            status=status,
            is_certified=is_certified,
            location=location,
            contact_phone=clean_text(item.get("virtualPhoneNumber")) or None,
            image_url=main_img,
            gallery_images=gallery,
            specs=specs,
            raw_card={
                "profileId": item.get("profileId"),
                "cityId": item.get("cityId"),
                "cityMaskingName": item.get("cityMaskingName"),
                "makeId": item.get("makeId"),
                "modelId": item.get("modelId"),
                "versionId": item.get("versionId"),
                "sellerType": item.get("sellerType"),
                "sellerName": item.get("sellerName"),
                "bodyStyleId": item.get("bodyStyleId"),
            },
        )

    def _fetch_partition(self, budget: str | None) -> list[CarListing]:
        """Paginate one CarWale /api/stocks/ slice (by budget bucket or full feed)."""
        collected: list[CarListing] = []
        seen_ids: set[str] = set()

        budget_param = f"&budget={budget}" if budget else ""
        next_url: str | None = (
            f"{self.stocks_api_url}?pn=1&city={self.city_id}&ps=24&sc=-1&so=-1{budget_param}&lcr=0&shouldfetchnearbycars=False"
        )
        page_idx = 0
        consecutive_dup_pages = 0
        max_pages_cap = self.max_pages if self.max_pages is not None else 1600

        while next_url:
            if self.stop_event.is_set():
                raise InterruptedError("Shutdown requested")
            page_idx += 1
            if page_idx > max_pages_cap:
                break

            resp = self.request("GET", next_url, headers=self._API_HEADERS)
            payload = resp.json()
            stocks = payload.get("stocks") or []
            if not stocks:
                break

            new_in_page = 0
            for item in stocks:
                parsed = self._parse_card(item)
                if parsed and parsed.listing_id not in seen_ids:
                    seen_ids.add(parsed.listing_id)
                    collected.append(parsed)
                    new_in_page += 1

            if new_in_page == 0:
                consecutive_dup_pages += 1
            else:
                consecutive_dup_pages = 0

            raw_next = clean_text(payload.get("nextPageUrl"))
            if not raw_next or consecutive_dup_pages >= 5:
                break
            next_url = urljoin(self.base_url, raw_next)

        return collected

    def iter_listing_pages(self) -> list[CarListing]:
        if self.city_id != -1 or self.max_pages is not None or not self.budget_buckets:
            return self._fetch_partition(None)

        collected: list[CarListing] = []
        seen_ids: set[str] = set()
        workers = min(len(self.budget_buckets), 15)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(self._fetch_partition, b): b for b in self.budget_buckets}
            for fut in as_completed(futs):
                bucket = futs[fut]
                items = fut.result()
                added = 0
                for item in items:
                    if item.listing_id not in seen_ids:
                        seen_ids.add(item.listing_id)
                        collected.append(item)
                        added += 1
                self.log.info("CarWale bucket %s: %d fetched (%d unique added)", bucket, len(items), added)

        self.log.info("CarWale partitioned extract complete: %d unique listings", len(collected))
        return collected

    def enrich_listing(self, listing: CarListing) -> CarListing:
        """Fetch full JSON details from CarWale's stock detail API."""
        if not self.requires_detail_fetch:
            return listing
        resp = self.request(
            "GET",
            f"{self.detail_api_base}{listing.listing_id}",
            headers=self._API_HEADERS,
        )
        self.parse_detail_page(listing, resp.text)
        return listing

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        payload = json.loads(html_text)
        data = ((payload.get("carInfo") or {}).get("data")) or {}
        if not isinstance(data, dict):
            return

        reg_no = clean_text(data.get("registrationNumber")) or None
        if reg_no:
            listing.registration_number = reg_no
            m_rto = _RTO_PREFIX_RE.match(re.sub(r"[^A-Z0-9]", "", reg_no.upper()))
            if m_rto and not listing.rto:
                listing.rto = m_rto.group(1)

        reg_city = clean_text(data.get("registerCity"))
        if not listing.rto and reg_city and reg_city.lower() not in ("not available", "na", "n/a"):
            listing.rto = reg_city

        reg_type = clean_text(data.get("regType"))
        if reg_type:
            listing.registration_type = reg_type

        make_month = clean_text(data.get("makeMonth"))
        make_year = clean_text(str(data.get("makeYear") or ""))
        if make_month and make_year:
            listing.make_month_year = f"{make_month} {make_year}"
        elif make_year and not listing.make_month_year:
            listing.make_month_year = make_year

        owners_raw = clean_text(data.get("noOfOwners"))
        if owners_raw:
            listing.ownership = owners_raw
            listing.owner_number = parse_owner_number(owners_raw) or listing.owner_number

        color = clean_text(data.get("color"))
        if color:
            listing.color = color

        ins_type = clean_text(data.get("insurance"))
        if ins_type and ins_type.lower() not in ("not available", "na"):
            listing.insurance_type = ins_type
        ins_exp = clean_text(data.get("insuranceExpiry"))
        if ins_exp and ins_exp.lower() not in ("not available", "na"):
            listing.insurance_validity = ins_exp

        if data.get("isSold"):
            listing.status = "Sold"
        elif data.get("isCertified"):
            listing.is_certified = True
            if listing.status == "Available":
                listing.status = "Certified"

        price_num = parse_int(str(data.get("priceNumeric") or ""))
        if price_num:
            listing.price_inr = price_num
        emi_num = _parse_carwale_emi(data.get("emiPrice"), listing.price_inr)
        if emi_num:
            listing.emi_inr = emi_num

        listing.dealer_last_updated = (
            clean_text(data.get("lastUpdatedDateIso") or data.get("lastUpdatedDate"))
            or listing.dealer_last_updated
        )
        listing.video_url = clean_text(data.get("videoUrl")) or listing.video_url
        listing.contact_phone = clean_text(data.get("virtualPhoneNumber")) or listing.contact_phone

        avail_at = clean_text(data.get("carAvailbaleAt"))
        city_name = clean_text(data.get("cityName"))
        if avail_at:
            listing.location = avail_at
        elif city_name and not listing.location:
            listing.location = city_name

        # Media & benefits
        img_list = dedupe_preserve_order(
            [clean_text(u) for u in (payload.get("imageList") or []) if clean_text(u)]
        )
        if img_list:
            listing.gallery_images = img_list
            listing.image_url = listing.image_url or img_list[0]

        highlights = dedupe_preserve_order(
            [clean_text(str(h)) for h in (payload.get("highlights") or []) if clean_text(str(h))]
        )
        if highlights:
            listing.benefits = highlights
            warranty_hits = [h for h in highlights if "warranty" in h.lower()]
            if warranty_hits and not listing.warranty:
                listing.warranty = "; ".join(warranty_hits)

        # Seller notes & seller address
        oc = payload.get("ownersComment") or {}
        seller = payload.get("seller") or {}
        note_parts = [
            clean_text(oc.get("specialMessage")),
            clean_text(oc.get("reasonForSell")),
        ]
        seller_name = clean_text(seller.get("name"))
        seller_addr = clean_text(seller.get("address"))
        if seller_name or seller_addr:
            note_parts.append(clean_text(f"Seller: {seller_name} {seller_addr}"))
        desc = " | ".join(p for p in note_parts if p)
        if desc:
            listing.description = desc
        mod_comment = clean_text(oc.get("modificationComment"))
        if mod_comment:
            listing.modifications = mod_comment

        # Features
        features = dict(listing.features)
        for kf in payload.get("keyFeatures") or []:
            if isinstance(kf, dict):
                nm = clean_text(kf.get("itemName"))
                val = clean_text(kf.get("itemValue")) or "Yes"
                if nm:
                    features[nm] = val
        for sec in payload.get("featuresV2") or []:
            if not isinstance(sec, dict):
                continue
            for item in sec.get("items") or []:
                if not isinstance(item, dict):
                    continue
                nm = clean_text(item.get("name"))
                val = clean_text(item.get("itemValue"))
                if nm and val and val.lower() not in ("no", "not applicable"):
                    features[nm] = val
        listing.features = features

        # Specifications + ARAI / User-Reported Mileage & EV Expected Range
        specs = dict(listing.specs)
        if data.get("makeMaskingName"):
            specs["Make Slug"] = clean_text(data["makeMaskingName"])
        if data.get("modelMaskingName"):
            specs["Model Slug"] = clean_text(data["modelMaskingName"])
        if data.get("versionId"):
            specs["Version ID"] = str(data["versionId"])
        if seller_name:
            specs["Seller"] = seller_name

        is_electric = (listing.fuel_type or "").lower() == "electric"
        for sec in payload.get("specificationsV2") or []:
            if not isinstance(sec, dict):
                continue
            for item in sec.get("items") or []:
                if not isinstance(item, dict):
                    continue
                nm = clean_text(item.get("name"))
                val = clean_text(item.get("itemValue"))
                if not nm or not val or val.lower() == "not applicable":
                    continue
                nm_low = nm.lower()
                if nm_low == "mileage":
                    specs[nm] = val
                    parsed_m = _parse_carwale_mileage_string(val, is_electric=is_electric)
                    specs.update(parsed_m)
                elif "expected range" in nm_low or "driving range" in nm_low:
                    if is_electric:
                        specs[nm] = val
                        m_rng = re.search(r"([0-9]+(?:\.[0-9]+)?)", val)
                        if m_rng:
                            specs["Expected Range"] = f"{m_rng.group(1)} km"
                    else:
                        specs["Tank Range"] = val
                else:
                    specs[nm] = val

        fuel_econ = clean_text(str(data.get("fuelEconomy") or ""))
        if fuel_econ and fuel_econ.lower() not in ("not available", "na", "n/a") and not is_electric:
            specs.setdefault("Fuel Economy", fuel_econ)

        listing.specs = specs


Scraper = CarWaleScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
