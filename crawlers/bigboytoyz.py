"""Big Boy Toyz (Pan-India: Delhi NCR, Mumbai, Bengaluru, Hyderabad, Ahmedabad) crawler module."""

from __future__ import annotations

from crawlers.base import (
    BaseDealerScraper,
    CarListing,
    clean_text,
    dedupe_preserve_order,
    infer_make_model,
    is_non_car_vehicle,
    parse_int,
    parse_owner_number,
    parse_price_inr,
    parse_year_from_text,
    run_module_cli,
)


class BigBoyToyzScraper(BaseDealerScraper):
    """Adapter for Big Boy Toyz via `api.v2.bigboytoyz.com/api/products` JSON API."""

    source_name = "bigboytoyz"
    dealer_name = "Big Boy Toyz"
    city_region = "Pan-India (Gurugram / Mumbai / Bengaluru / Hyderabad / Ahmedabad)"
    dealer_type = "multi_city"
    base_url = "https://www.bigboytoyz.com"
    api_base = "https://api.v2.bigboytoyz.com/api"
    cdn_base = "https://cdn.bigboytoyz.com/new-version/products/product/"
    default_delay = 0.2
    detail_workers = 8

    def iter_listing_pages(self) -> list[CarListing]:
        resp = self.request("GET", f"{self.api_base}/products?limit=2000")
        products = resp.json().get("products", [])
        collected: list[CarListing] = []
        seen_ids: set[str] = set()

        for prod in products:
            if str(prod.get("status")) != "1":
                continue
            if str(prod.get("stock")) != "1" and str(prod.get("booked")) != "1":
                continue
            listing_id = str(prod.get("id", "")).strip()
            if not listing_id or listing_id in seen_ids:
                continue
            seen_ids.add(listing_id)

            slug = prod.get("posturl") or listing_id
            url = f"{self.base_url}/used-luxury-cars/{slug}-detail-page"
            title = clean_text(prod.get("proname"))
            if is_non_car_vehicle(title, body_type=prod.get("vehicleType")):
                continue
            price_num = prod.get("proprice_numeric")
            try:
                price_num_val = int(float(price_num)) if price_num not in (None, "") else 0
            except (TypeError, ValueError):
                price_num_val = 0
            price_inr = price_num_val if price_num_val > 0 else parse_price_inr(prod.get("proprice"))
            img_name = prod.get("prolistimage")
            image_url = f"{self.cdn_base}{img_name}" if img_name else None

            if str(prod.get("booked")) == "1":
                status = "Booked"
            elif str(prod.get("certified")) == "1":
                status = "Certified"
            else:
                status = "Available"

            make, model = infer_make_model(title)
            collected.append(
                CarListing(
                    source=self.source_name,
                    segment="demo" if str(prod.get("demo")) == "1" else "used",
                    listing_id=listing_id,
                    url=url,
                    title=title,
                    make=make,
                    model=model,
                    price_inr=price_inr,
                    price_raw=str(prod.get("proprice") or "") or None,
                    year=parse_year_from_text(str(prod.get("registrationYear") or "")),
                    kms=parse_int(str(prod.get("kmDriven") or "")),
                    fuel_type=prod.get("fuelType") or None,
                    location=prod.get("regstate") or self.city_region,
                    brand_id=str(prod.get("brandid")) if prod.get("brandid") else None,
                    status=status,
                    is_certified=str(prod.get("certified")) == "1",
                    image_url=image_url,
                    raw_card={"posturl": slug, "stock": prod.get("stock"), "status": prod.get("status")},
                )
            )
        return collected

    def enrich_listing(self, listing: CarListing) -> CarListing:
        resp = self.request("GET", f"{self.api_base}/products/{listing.listing_id}")
        self.parse_detail_page(listing, resp.text)
        return listing

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        import json

        data = json.loads(html_text)
        prod = data.get("product") or {}
        if not prod:
            return

        brand = (data.get("brand") or {}).get("bname")
        bmodel = (data.get("brandModel") or {}).get("modelname")
        if brand:
            listing.make = clean_text(brand)
        if bmodel:
            listing.model = clean_text(bmodel)

        listing.year = listing.year or parse_year_from_text(str(prod.get("registrationYear") or ""))
        listing.kms = listing.kms or parse_int(str(prod.get("kmDriven") or ""))
        listing.fuel_type = listing.fuel_type or prod.get("fuelType") or None
        listing.transmission = prod.get("transmission") or None
        listing.body_type = prod.get("vehicleType") or None
        listing.ownership = prod.get("ownership") or None
        listing.owner_number = parse_owner_number(listing.ownership)
        listing.color = prod.get("exteriorColor") or None
        listing.rto = prod.get("registrationState") or prod.get("regstate") or None
        listing.description = clean_text(prod.get("shortdesc")) or None

        specs: dict[str, str] = {}
        for k, label in (
            ("registrationYear", "Registration Year"),
            ("kmDriven", "KM Driven"),
            ("fuelType", "Fuel Type"),
            ("transmission", "Transmission"),
            ("ownership", "Ownership"),
            ("vehicleType", "Body Type"),
            ("engineCapacity", "Engine Capacity"),
            ("peak_power", "Peak Power"),
            ("peak_torque", "Peak Torque"),
            ("exteriorColor", "Exterior Color"),
            ("interiorColor", "Interior Color"),
            ("drive", "Drive"),
            ("seating_capacity", "Seating Capacity"),
            ("registrationState", "Reg. State"),
        ):
            val = prod.get(k)
            if val:
                specs[label] = clean_text(str(val))
        listing.specs = specs

        features: dict[str, str] = {}
        raw_features = data.get("carFeatures")
        if isinstance(raw_features, dict):
            skip_keys = {"id", "id_", "pid", "added", "modified", "status"}
            for fk, fv in raw_features.items():
                if fk in skip_keys or fv in (None, "", "NA", "N/A"):
                    continue
                features[clean_text(str(fk))] = clean_text(str(fv))
        elif isinstance(raw_features, list):
            for feat in raw_features:
                if isinstance(feat, dict):
                    fname = feat.get("featurename") or feat.get("name")
                    if fname:
                        features[clean_text(str(fname))] = "Yes"
        listing.features = features

        imgs: list[str] = []
        for group_key in ("productImages", "exteriorImages", "interiorImages"):
            for item in data.get(group_key) or []:
                if isinstance(item, dict):
                    u = item.get("pgalimage") or item.get("image") or item.get("url")
                    if u:
                        imgs.append(u if str(u).startswith("http") else f"https://cdn.bigboytoyz.com/products/{listing.listing_id}/gallery/{u}")
                elif isinstance(item, str):
                    imgs.append(item)
        listing.gallery_images = dedupe_preserve_order(imgs)


Scraper = BigBoyToyzScraper

if __name__ == "__main__":
    run_module_cli(Scraper)
