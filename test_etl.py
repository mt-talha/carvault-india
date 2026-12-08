#!/usr/bin/env python3
"""Automated tests for modular crawlers, parallel detail fetch, and incremental ETL."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

from backend.db import connect_postgres

from crawlers import CRAWLER_REGISTRY
from crawlers.autobest import AutobestScraper
from crawlers.base import (
    BaseDealerScraper,
    CarListing,
    infer_make_model,
    is_non_car_vehicle,
    normalize_registration_number,
    parse_owner_number,
    parse_price_inr,
    parse_year_from_text,
)
from crawlers.bigboytoyz import BigBoyToyzScraper
from crawlers.carmax import CarMaxScraper
from crawlers.cars24 import Cars24Scraper
from crawlers.carstreet import CarStreetScraper
from crawlers.carwale import CarWaleScraper, _parse_carwale_emi
from crawlers.jollymotors import JollyMotorsScraper
from crawlers.kamdhenucars import KamdhenuScraper
from crawlers.luxemoto import LuxeMotoScraper
from crawlers.luxurymotorz import LuxuryMotorzScraper
from crawlers.luxuryride import LuxuryRideScraper
from crawlers.spinny import SpinnyScraper
from etl import run_etl


class FakeDealerScraper(BaseDealerScraper):
    """In-memory mock crawler module to test parallel ETL and failure isolation."""

    source_name = "fakedealer"
    dealer_name = "Fake Dealer"
    city_region = "Test City"
    base_url = "https://example.com"
    default_delay = 0.0
    detail_workers = 4

    def __init__(
        self,
        source_name: str,
        cards: list[CarListing],
        details: dict[str, dict],
        fail_extract: bool = False,
        fail_detail_ids: set[str] | None = None,
    ) -> None:
        super().__init__(delay=0.0)
        self.source_name = source_name
        self.cards = cards
        self.details = details
        self.fail_extract = fail_extract
        self.fail_detail_ids = fail_detail_ids or set()
        self.detail_calls: list[str] = []

    def iter_listing_pages(self) -> list[CarListing]:
        if self.fail_extract:
            raise RuntimeError(f"Simulated extract failure for {self.source_name}")
        return [CarListing(**vars(c)) for c in self.cards]

    def enrich_listing(self, listing: CarListing) -> CarListing:
        if listing.listing_id in self.fail_detail_ids:
            raise RuntimeError(f"Simulated detail failure for {listing.listing_id}")
        self.detail_calls.append(listing.listing_id)
        for k, v in self.details.get(listing.listing_id, {}).items():
            setattr(listing, k, v)
        return listing

    def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
        pass


class TestRegistryAndNormalization(unittest.TestCase):
    def test_all_22_crawler_modules_registered(self) -> None:
        self.assertGreaterEqual(len(CRAWLER_REGISTRY), 22)
        for key in (
            "kamdhenucars", "navinmotors", "bestmotors", "rkmotors", "carmax",
            "hariramcars", "jollymotors", "carstreet", "autobest", "luxuryride",
            "autolounge", "cherishcars", "elitecarz", "newfairdealcarbazar", "mycar",
            "luxurymotorz", "luxemoto", "harmanmotors", "ascars", "bigboytoyz",
            "spinny", "cars24", "carwale",
        ):
            self.assertIn(key, CRAWLER_REGISTRY)

    def test_registration_normalization_and_carwale_parsing(self) -> None:
        self.assertEqual(normalize_registration_number("MH 12 GV-5252"), "MH12GV5252")
        self.assertEqual(normalize_registration_number("23 BH 1234 AB"), "23BH1234AB")
        self.assertIsNone(normalize_registration_number("AP09******"))
        self.assertIsNone(normalize_registration_number("ASXXXXXXXXX"))
        self.assertIsNone(normalize_registration_number("7229"))
        self.assertIsNone(normalize_registration_number("TG138948"))
        self.assertIsNone(normalize_registration_number("NOTPROVIDED"))
        self.assertIsNone(normalize_registration_number("XX00XX0000"))
        self.assertIsNone(normalize_registration_number("UP32XX0000"))
        self.assertIsNone(normalize_registration_number("MH00XX0000"))
        self.assertIsNone(normalize_registration_number("NA001001"))
        self.assertIsNone(normalize_registration_number("DL3C0000"))

        cw = CarWaleScraper(delay=0.0)
        try:
            card = cw._parse_card({
                "stockId": "abc12345",
                "profileId": "D999",
                "url": "/used/mumbai/hyundai-creta/abc12345/",
                "carName": "Hyundai Creta SX (O) 1.4 Turbo 7 DCT",
                "makeName": "Hyundai",
                "rootName": "Creta",
                "versionName": "SX (O) 1.4 Turbo 7 DCT",
                "makeYear": 2021,
                "priceNumeric": "1250000",
                "price": "12.5 Lakh",
                "kmNumeric": "32000",
                "fuel": "Petrol",
                "transmission": "Automatic (DCT)",
                "bodyStyleId": "11",
                "cityName": "Mumbai",
                "areaName": "Andheri (W)",
                "isCertified": True,
                "stockImages": ["https://imgd.aeplcdn.com/sample.jpg"],
            })
            self.assertIsNotNone(card)
            assert card is not None
            self.assertEqual(card.source, "carwale")
            self.assertEqual(card.body_type, "SUV")
            self.assertEqual(card.price_inr, 1250000)

            detail_payload = {
                "carInfo": {
                    "data": {
                        "registrationNumber": "MH02AB1234",
                        "noOfOwners": "First",
                        "color": "White",
                        "insurance": "Comprehensive",
                        "makeMonth": "Jun",
                        "makeYear": "2021",
                        "regType": "Individual",
                    }
                },
                "specificationsV2": [
                    {
                        "name": "Engine & Transmission",
                        "items": [
                            {"name": "Mileage", "itemValue": "ARAI: 17 kmpl | User Reported: 15.5 kmpl"},
                            {"name": "Expected Range", "itemValue": "850"},
                        ],
                    }
                ],
                "highlights": ["Certified Car", "1 Year Warranty"],
            }
            cw.parse_detail_page(card, json.dumps(detail_payload))
            self.assertEqual(card.registration_number, "MH02AB1234")
            self.assertEqual(card.rto, "MH02")
            self.assertEqual(card.owner_number, 1)
            self.assertEqual(card.specs.get("ARAI Mileage"), "17 kmpl")
            self.assertEqual(card.specs.get("User Reported Mileage"), "15.5 kmpl")
            self.assertEqual(card.specs.get("Tank Range"), "850")
            self.assertNotIn("Expected Range", card.specs)
            self.assertEqual(_parse_carwale_emi("₹ 7.00 Lakh", 41000000), 700000)
            self.assertIsNone(_parse_carwale_emi("7", 41000000))
        finally:
            cw.close()

    def test_price_normalization_including_compound_units(self) -> None:
        self.assertEqual(parse_price_inr("1390000"), 1390000)
        self.assertEqual(parse_price_inr("₹8,25,000"), 825000)
        self.assertEqual(parse_price_inr("₹ 9.90 L"), 990000)
        self.assertEqual(parse_price_inr("₹65 Lakhs 75 thousand"), 6575000)
        self.assertEqual(parse_price_inr("₹1 Crore 19 Lakhs"), 11900000)
        self.assertEqual(parse_price_inr("₹61.00L"), 6100000)
        self.assertIsNone(parse_price_inr("BOOKED"))
        self.assertIsNone(parse_price_inr("₹ Sold"))

    def test_owner_and_make_model(self) -> None:
        self.assertEqual(parse_owner_number("First"), 1)
        self.assertEqual(parse_owner_number("2 nd Owner"), 2)
        self.assertEqual(infer_make_model("2023 BMW 520d Luxury Line"), ("BMW", "520d"))
        self.assertEqual(infer_make_model("Land Rover Discovery Sport LE"), ("Land Rover", "Discovery"))
        self.assertEqual(infer_make_model("2019 October Mercedes E220 CDI"), ("Mercedes-Benz", "E220"))
        self.assertEqual(infer_make_model("2011 Used BMW 330d Convertible"), ("BMW", "330d"))
        self.assertEqual(infer_make_model("76000 BMW X7 X-Drive 30d"), ("BMW", "X7"))
        self.assertEqual(infer_make_model("Mercedes- Benz S-Class S 350d"), ("Mercedes-Benz", "S-Class"))
        self.assertEqual(infer_make_model("Morris Garage Hector Sharp"), ("MG Motors", "Hector"))
        self.assertEqual(parse_year_from_text("2021 Model Insurance till 2030"), 2021)
        self.assertTrue(is_non_car_vehicle("Ducati Panigale V4", make="Ducati", body_type="Sports Bike"))
        self.assertTrue(is_non_car_vehicle("2018 Indian Scout Sixty", make="Indian", body_type="Crusier"))
        self.assertTrue(is_non_car_vehicle("Volvo Eicher 10.9L (Modified)", make="Volvo", body_type="Modified Bus"))
        self.assertTrue(is_non_car_vehicle("Force Traveller Political Campaigning Caravan", make="Force"))
        self.assertFalse(is_non_car_vehicle("Force Motors Force Gurkha Soft Top 4X4", make="Force Motors"))
        self.assertFalse(is_non_car_vehicle("Honda City Sport", make="Honda"))


class TestSiteSpecificParsers(unittest.TestCase):
    def test_kamdhenu_premium_booked_price_recovery(self) -> None:
        html_doc = """
        <div class="row overview_box">
          <div class="col-sm-6 box"><div class="inner-box"><span>Make</span><strong>Land Rover</strong></div></div>
          <div class="col-sm-6 box"><div class="inner-box"><span>Price</span><strong>BOOKED</strong></div></div>
          <div class="col-sm-6 box"><div class="inner-box"><span>Transmission</span><strong>Automatic</strong></div></div>
        </div>
        <div class="km-assured-area">
          <div class="reg-price"><p class="price"><strong>2499000</strong></p></div>
          <div class="market-price"><p class="price"><strong>2599000</strong></p></div>
          <div class="title"><p class="price"><strong>100000</strong></p></div>
        </div>
        """
        s = KamdhenuScraper(delay=0.0)
        try:
            item = CarListing(
                source="kamdhenucars", segment="premium", listing_id="3631",
                url="https://kamdhenucars.com/buy-premium-cars/lr-3631",
                title="Land Rover Discovery Sport LE", price_inr=None, price_raw="BOOKED",
                year=2019, kms=72000, fuel_type="Diesel", status="Booked",
            )
            s.parse_detail_page(item, html_doc)
            self.assertEqual(item.price_inr, 2499000)
            self.assertEqual(item.market_price_inr, 2599000)
            self.assertEqual(item.savings_inr, 100000)
            self.assertEqual(item.transmission, "Automatic")
        finally:
            s.close()

    def test_carmax_bootstrap_card_and_vdp(self) -> None:
        card_html = """
        <div id="listdata"><div class="card ">
          <div class="img-wrapper"><a href="/vdp/4939619"><img src="https://cdn/1.jpg"></a></div>
          <div class="card-body">
            <a href="/vdp/4939619"><h5 class="card-title">Hyundai Grand i10 NIOS</h5></a>
            <div class="card-details">
              <div class="d-flex"><div class="icon-card trans-icon"></div><div class="icon-text">Automatic</div></div>
              <div class="d-flex"><div class="icon-card fuel-icon"></div><div class="icon-text">Petrol</div></div>
              <div class="d-flex"><div class="icon-card calender-icon"></div><div class="icon-text">Year - 2024</div></div>
              <div class="d-flex"><div class="icon-card road-icon"></div><div class="icon-text">13,000 KMS</div></div>
              <div class="price">₹ <span>7.25 L</span></div>
            </div>
          </div>
        </div></div>
        """
        vdp_html = """
        <section class="vdp_wrapper"><article><ul>
          <li><span><span>Owner</span></span><strong>First</strong></li>
          <li><span><span>Registration Number</span></span><strong>GJ15XXXXXX</strong></li>
        </ul></article></section>
        """
        s = CarMaxScraper(delay=0.0)
        try:
            cards = s._extract_cards(card_html)
            self.assertEqual(len(cards), 1)
            self.assertEqual(cards[0].price_inr, 725000)
            self.assertEqual(cards[0].year, 2024)
            self.assertEqual(cards[0].kms, 13000)
            s.parse_detail_page(cards[0], vdp_html)
            self.assertEqual(cards[0].owner_number, 1)
            self.assertEqual(cards[0].rto, "GJ15")
        finally:
            s.close()

    def test_jolly_luxuryride_carstreet_autobest_luxemoto_spinny_parsers(self) -> None:
        # Jolly exact class matching
        jm = JollyMotorsScraper(delay=0.0)
        j_cards = jm._extract_cards("""
        <div class="sesproduct_grid">
          <div class="sesproduct_grid_thumb"><a href="/stores/product/2299" class="sesproduct_thumb_img"></a></div>
          <div class="jm_badge"><span>Booked</span></div>
          <div class="sesproduct_grid_info">
            <div class="sesproduct_grid_info_title"><a href="/stores/product/2299" title="Hyundai Venue 2023">Hyundai Venue 2023</a></div>
            <div class="_shortinfo"><span>2023</span><span>32,300 km</span><span>Petrol</span><span>Automatic</span></div>
            <div class="sesproduct_price"><span class="current_value">₹8,25,000</span></div>
          </div>
        </div>""")
        jm.close()
        self.assertEqual(len(j_cards), 1)
        self.assertEqual(j_cards[0].price_inr, 825000)

        # LuxuryRide compound price
        lr = LuxuryRideScraper(delay=0.0)
        lr_cards = lr._extract_cards("""
        <div class="listing-post"><div class="featured-property">
          <span class="date-car">2022</span>
          <a href="https://luxuryrideofficial.com/body/suv/" class="car-body">SUV</a>
          <h3 class="title"><a href="https://luxuryrideofficial.com/listing/gle/">Mercedes-Benz GLE 300d</a></h3>
          <ul><li class="mileages">24244 km</li><li class="fuel">Diesel</li><li class="color">Blue</li></ul>
          <div class="price"><span class="sale_price">₹65 Lakhs 75 thousand</span></div>
        </div></div>""")
        lr.close()
        self.assertEqual(lr_cards[0].price_inr, 6575000)

        # CarStreet
        cs = CarStreetScraper(delay=0.0)
        cs_cards = cs._extract_cards("""
        <div class="car-block-three">
          <h6 class="title"><a href="https://www.carstreetindia.com/car/glc_996.htm">Mercedes-Benz GLC</a></h6>
          <div class="product-price-container"><h6>Car Street Fixed Price : <span>₹65,00,000</span></h6></div>
          <ul><li>2024</li><li>Petrol</li><li>2400 Km</li><li>1st Owner</li></ul>
        </div>""")
        cs.close()
        self.assertEqual(cs_cards[0].listing_id, "996")
        self.assertEqual(cs_cards[0].price_inr, 6500000)

        # Autobest sold flag
        ab = AutobestScraper(delay=0.0)
        ab_cards, has_non_sold = ab._extract_cards("""
        <div id="car-container"><div class="innr__abecar"><a href="/pre-owned-cars/a4-6">
          <div class="carTag sold">sold</div>
          <div class="abe_car_lfttxt"><span title="Audi A4">Audi A4</span></div>
          <div class="abe_car_rghttxt"><span>2024</span><p>₹ 4000000</p></div>
        </a></div></div>""")
        ab.close()
        self.assertFalse(has_non_sold)
        self.assertEqual(ab_cards[0].status, "Sold")

        # LuxeMoto
        lx = LuxeMotoScraper(delay=0.0)
        lx_cards = lx._extract_cards("""
        <div data-framer-name="CarCard">
          <a href="./luxe-cars/range-rover-evoque">In-Stock 2019 RANGE ROVER EVOQUE 59500 kms • DIESEL • 2019 ₹21.50L</a>
        </div>""", "luxe")
        lx.close()
        self.assertEqual(lx_cards[0].price_inr, 2150000)
        self.assertEqual(lx_cards[0].url, "https://luxemoto.in/luxe-cars/range-rover-evoque")

        # LuxuryMotorz
        lm = LuxuryMotorzScraper(delay=0.0)
        lm.close()
        # Spinny inline parser
        sp = SpinnyScraper(delay=0.0)
        sp_item = sp._parse_item({
            "id": 123, "make": "Honda", "model": "City", "variant": "ZX CVT",
            "price": 1150000, "mileage": 22000, "make_year": 2022,
            "fuel_type": "petrol", "transmission": "automatic", "no_of_owners": 1,
            "city": "Bangalore", "permanent_url": "/buy-used-cars/bangalore/honda/city/123/",
        })
        sp.close()
        self.assertEqual(sp_item.price_inr, 1150000)
        self.assertEqual(sp_item.owner_number, 1)

        # BigBoyToyz dict carFeatures & specs
        bbt = BigBoyToyzScraper(delay=0.0)
        bbt_item = CarListing(
            source="bigboytoyz", segment="used", listing_id="923",
            url="https://www.bigboytoyz.com/used-luxury-cars/v220d-detail-page",
            title="Mercedes-Benz V220d", price_inr=5200000, price_raw="5200000",
            year=None, kms=None, fuel_type=None,
        )
        bbt.parse_detail_page(bbt_item, json.dumps({
            "product": {"registrationYear": "2020", "kmDriven": "22000", "fuelType": "Diesel", "transmission": "7G Tronic"},
            "brand": {"bname": "Mercedes-Benz"},
            "brandModel": {"modelname": "V-Class"},
            "carFeatures": {"id": "165", "abs": "Yes", "airbags": "6", "android": "NA"},
            "productImages": [{"pgalimage": "https://cdn.bigboytoyz.com/a.jpg"}],
        }))
        bbt.close()
        self.assertEqual(bbt_item.make, "Mercedes-Benz")
        self.assertEqual(bbt_item.features, {"abs": "Yes", "airbags": "6"})
        self.assertEqual(bbt_item.gallery_images, ["https://cdn.bigboytoyz.com/a.jpg"])


class TestParallelETLAndPerModuleIsolation(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        root = Path(self.tmpdir.name)
        self.db_url = os.getenv(
            "DATABASE_URL", "postgresql://carvault:carvault@127.0.0.1:5432/carvault"
        ).strip()
        self.schema = f"test_etl_{uuid.uuid4().hex[:12]}"
        admin = connect_postgres(self.db_url)
        try:
            admin.execute(f'CREATE SCHEMA "{self.schema}"')
            admin.commit()
        finally:
            admin.close()
        self.log_path = root / "etl.log"
        self.out_json = root / "listings.json"
        self.report_json = root / "etl_report.json"

    def tearDown(self) -> None:
        admin = connect_postgres(self.db_url)
        try:
            admin.execute(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE')
            admin.commit()
        finally:
            admin.close()
        self.tmpdir.cleanup()

    def _car(self, src: str, lid: str, price: int, status: str = "Available") -> CarListing:
        return CarListing(
            source=src, segment="all", listing_id=lid,
            url=f"https://example.com/{src}/{lid}", title=f"{src} Car {lid}",
            price_inr=price, price_raw=str(price), year=2023, kms=15000,
            fuel_type="Petrol", status=status,
        )

    def test_parallel_etl_sync_and_module_failure_isolation(self) -> None:
        details_a = {
            "1": {"transmission": "Automatic", "specs": {"Color": "White"}},
            "2": {"transmission": "Manual", "specs": {"Color": "Silver"}},
            "3": {"transmission": "Automatic", "specs": {"Color": "Black"}},
        }
        details_b = {
            "10": {"transmission": "Manual", "specs": {"Color": "Red"}},
        }

        # Run 1: Both modules succeed, fetching all details in parallel
        a1 = FakeDealerScraper("dealer_a", [self._car("dealer_a", "1", 500000), self._car("dealer_a", "2", 800000)], details_a)
        b1 = FakeDealerScraper("dealer_b", [self._car("dealer_b", "10", 600000)], details_b)
        r1 = run_etl(
            db_url=self.db_url, db_schema=self.schema, out_json=self.out_json, report_json=self.report_json,
            log_file=self.log_path,
            sites=["dealer_a", "dealer_b"],
            scrapers={"dealer_a": a1, "dealer_b": b1},
        )
        self.assertEqual(r1["status"], "success")
        self.assertEqual(r1["totals"]["inserted"], 3)
        self.assertEqual(r1["totals"]["details_fetched"], 3)

        # Run 2: dealer_a updates car 2, removes car 1, adds car 3; dealer_b FAILS extract!
        # Must update/remove dealer_a, preserve dealer_b active car 10, and log dealer_b failure in site_runs!
        a2 = FakeDealerScraper(
            "dealer_a",
            [self._car("dealer_a", "2", 750000, "Booked"), self._car("dealer_a", "3", 1200000)],
            details_a,
        )
        b2_fail = FakeDealerScraper("dealer_b", [], details_b, fail_extract=True)
        r2 = run_etl(
            db_url=self.db_url, db_schema=self.schema, out_json=self.out_json, report_json=self.report_json,
            log_file=self.log_path,
            sites=["dealer_a", "dealer_b"],
            scrapers={"dealer_a": a2, "dealer_b": b2_fail},
        )
        self.assertEqual(r2["status"], "partial_error")
        self.assertEqual(r2["totals"]["failed_sites"], 1)
        self.assertEqual(r2["sites"]["dealer_a"]["updated"], 1)
        self.assertEqual(r2["sites"]["dealer_a"]["removed"], 1)
        self.assertEqual(r2["sites"]["dealer_a"]["inserted"], 1)
        self.assertEqual(r2["sites"]["dealer_b"]["status"], "failed")
        self.assertEqual(r2["sites"]["dealer_b"]["phase"], "extract_listings")
        self.assertIn("Simulated extract failure", r2["sites"]["dealer_b"]["error_message"])

        snap = json.loads(self.out_json.read_text(encoding="utf-8"))
        self.assertEqual(snap["total_active_listings"], 3)  # dealer_a: 2,3 + preserved dealer_b: 10
        self.assertEqual([(x["source"], x["listing_id"]) for x in snap["listings"]], [
            ("dealer_a", "2"), ("dealer_a", "3"), ("dealer_b", "10"),
        ])

        conn = connect_postgres(self.db_url, schema=self.schema)
        try:
            sr_fail = conn.execute("SELECT status, phase, error_type FROM site_runs WHERE run_id=2 AND site='dealer_b'").fetchone()
            self.assertEqual(tuple(sr_fail.values()), ("failed", "extract_listings", "RuntimeError"))
            ph2 = conn.execute("SELECT price_inr FROM price_history WHERE source='dealer_a' AND listing_id='2' ORDER BY id").fetchall()
            self.assertEqual([p[0] for p in ph2], [800000, 750000])
        finally:
            conn.close()

        # Run 3: dealer_a car 1 reappears (reactivated); dealer_b recovers unchanged (no redundant detail fetch)
        a3 = FakeDealerScraper(
            "dealer_a",
            [self._car("dealer_a", "1", 495000), self._car("dealer_a", "2", 750000, "Booked"), self._car("dealer_a", "3", 1200000)],
            details_a,
        )
        b3 = FakeDealerScraper("dealer_b", [self._car("dealer_b", "10", 600000)], details_b)
        r3 = run_etl(
            db_url=self.db_url, db_schema=self.schema, out_json=self.out_json, report_json=self.report_json,
            log_file=self.log_path,
            sites=["dealer_a", "dealer_b"],
            scrapers={"dealer_a": a3, "dealer_b": b3},
        )
        self.assertEqual(r3["status"], "success")
        self.assertEqual(r3["totals"]["reactivated"], 1)
        self.assertEqual(r3["totals"]["unchanged"], 3)
        self.assertEqual(b3.detail_calls, [])  # unchanged car 10 skipped detail fetch!

    def test_sigterm_interrupt_checkpoints_and_resumes_without_restarting_over(self) -> None:
        cards = [self._car("dealer_sig", str(i), 500000 + i * 10000) for i in range(1, 6)]
        details = {str(i): {"transmission": "Automatic", "specs": {"Color": "White"}} for i in range(1, 6)}
        stop_ev = threading.Event()

        class InterruptingScraper(FakeDealerScraper):
            def enrich_listing(self, listing: CarListing) -> CarListing:
                res = super().enrich_listing(listing)
                if len(self.detail_calls) >= 2:
                    stop_ev.set()
                return res

        # Run 1: Interrupted after 2 of 5 detail pages (with checkpoint_batch_size=1)
        s1 = InterruptingScraper("dealer_sig", cards, details)
        s1.detail_workers = 1
        log_path = Path(self.tmpdir.name) / "logs" / "etl.log"
        r1 = run_etl(
            db_url=self.db_url, db_schema=self.schema, out_json=self.out_json, report_json=self.report_json,
            log_file=log_path, sites=["dealer_sig"], scrapers={"dealer_sig": s1},
            stop_event=stop_ev, checkpoint_batch_size=1,
        )
        self.assertEqual(r1["status"], "interrupted")
        self.assertEqual(len(s1.detail_calls), 2)
        self.assertTrue(log_path.exists())
        self.assertIn("Starting ETL run #1", log_path.read_text(encoding="utf-8"))

        # Verify PostgreSQL has all 5 cards saved, 2 already have details_fetched_at, and run is 'interrupted' (not 'running')
        conn = connect_postgres(self.db_url, schema=self.schema)
        try:
            run_status = conn.execute("SELECT status FROM etl_runs WHERE run_id=1").fetchone()[0]
            self.assertEqual(run_status, "interrupted")
            detailed_cnt = conn.execute("SELECT COUNT(*) FROM listings WHERE details_fetched_at IS NOT NULL").fetchone()[0]
            total_cnt = conn.execute("SELECT COUNT(*) FROM listings WHERE is_active=1").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(total_cnt, 5)
        self.assertEqual(detailed_cnt, 2)

        # Run 2 (Restart): Must NOT re-fetch the 2 already-checkpointed cars; only fetches remaining 3!
        s2 = FakeDealerScraper("dealer_sig", cards, details)
        s2.detail_workers = 1
        r2 = run_etl(
            db_url=self.db_url, db_schema=self.schema, out_json=self.out_json, report_json=self.report_json,
            log_file=log_path, sites=["dealer_sig"], scrapers={"dealer_sig": s2},
            checkpoint_batch_size=1,
        )
        self.assertEqual(r2["status"], "success")
        self.assertEqual(len(s2.detail_calls), 3)
        self.assertEqual(set(s1.detail_calls) | set(s2.detail_calls), {"1", "2", "3", "4", "5"})
        self.assertEqual(set(s1.detail_calls) & set(s2.detail_calls), set())

    def test_preserve_existing_details_retains_detail_only_fields_and_cars24_interrupt(self) -> None:
        # Card lacks fuel_type, year, kms, location; detail page supplies them.
        card1 = CarListing(
            source="detail_only_dealer", segment="used", listing_id="99",
            url="https://example.com/99", title="BMW 520d",
            price_inr=4500000, price_raw="4500000", year=None, kms=None, fuel_type=None,
            location=None,
        )
        details_map = {
            "99": {
                "fuel_type": "Diesel",
                "year": 2022,
                "kms": 18000,
                "location": "Ludhiana, Punjab",
                "transmission": "Automatic",
            }
        }
        s1 = FakeDealerScraper("detail_only_dealer", [card1], details_map)
        r1 = run_etl(
            db_url=self.db_url, db_schema=self.schema, out_json=self.out_json, report_json=self.report_json,
            log_file=self.log_path,
            sites=["detail_only_dealer"], scrapers={"detail_only_dealer": s1},
        )
        self.assertEqual(r1["totals"]["inserted"], 1)

        # Second run with identical card (still None for detail-only fields): must NOT wipe fuel_type/year/kms/location!
        card2 = CarListing(
            source="detail_only_dealer", segment="used", listing_id="99",
            url="https://example.com/99", title="BMW 520d",
            price_inr=4500000, price_raw="4500000", year=None, kms=None, fuel_type=None,
            location=None,
        )
        s2 = FakeDealerScraper("detail_only_dealer", [card2], details_map)
        r2 = run_etl(
            db_url=self.db_url, db_schema=self.schema, out_json=self.out_json, report_json=self.report_json,
            log_file=self.log_path,
            sites=["detail_only_dealer"], scrapers={"detail_only_dealer": s2},
        )
        self.assertEqual(r2["totals"]["updated"], 0)
        self.assertEqual(r2["totals"]["unchanged"], 1)
        conn = connect_postgres(self.db_url, schema=self.schema)
        try:
            row = conn.execute("SELECT fuel_type, year, kms, location FROM listings WHERE listing_id='99'").fetchone()
        finally:
            conn.close()
        self.assertEqual(tuple(row.values()), ("Diesel", 2022, 18000, "Ludhiana, Punjab"))

        # Cars24Scraper raises InterruptedError when stop_event is already set
        ev = threading.Event()
        ev.set()
        c24 = Cars24Scraper(delay=0.0, stop_event=ev)
        try:
            with self.assertRaises(InterruptedError):
                c24.iter_listing_pages()
        finally:
            c24.close()

    def test_incremental_mileage_reference_preserves_ai_and_spinny_cache(self) -> None:
        from scripts.build_mileage_reference import build_mileage_reference

        items = [
            CarListing(
                source="spinny", segment="used", listing_id="s1",
                url="https://spinny.com/swift", title="2022 Maruti Suzuki Swift VXi",
                make="Maruti Suzuki", model="Swift", year=2022, kms=20000,
                fuel_type="Petrol", transmission="Manual", price_inr=620000, price_raw="620000",
                location="Delhi",
            ),
            CarListing(
                source="harmanmotors", segment="used", listing_id="h1",
                url="https://harmanmotors.in/cars/macan", title="2019 Porsche Macan",
                make="Porsche", model="Macan", year=2019, kms=40000,
                fuel_type="Petrol", transmission="Automatic", price_inr=4500000, price_raw="4500000",
                location="Kochi",
            ),
            CarListing(
                source="carstreet", segment="used", listing_id="c1",
                url="https://carstreet.in/m2", title="2020 BMW M2",
                make="BMW", model="M2", year=2020, kms=15000,
                fuel_type="CNG", transmission="Manual", price_inr=5500000, price_raw="5500000",
                location="Delhi",
            ),
            CarListing(
                source="elitecarz", segment="used", listing_id="e1",
                url="https://elitecarz.in/sierra-ev", title="2026 Tata Sierra EV",
                make="Tata", model="Sierra", year=2026, kms=1000,
                fuel_type="Electric", transmission="Automatic", price_inr=2200000, price_raw="2200000",
                location="Delhi",
            ),
        ]
        s_spin = FakeDealerScraper("spinny", [items[0]], {})
        s_harman = FakeDealerScraper("harmanmotors", [items[1]], {})
        s_cs = FakeDealerScraper("carstreet", [items[2]], {})
        s_el = FakeDealerScraper("elitecarz", [items[3]], {})
        run_etl(
            db_url=self.db_url, db_schema=self.schema, out_json=self.out_json, report_json=self.report_json,
            log_file=self.log_path,
            sites=["spinny", "harmanmotors", "carstreet", "elitecarz"],
            scrapers={"spinny": s_spin, "harmanmotors": s_harman, "carstreet": s_cs, "elitecarz": s_el},
        )

        ref_path = Path(self.tmpdir.name) / "mileage_reference.json"
        ref_path.write_text(
            json.dumps({
                "exact": {
                    "maruti suzuki|swift|petrol|manual": {"value": 22.38, "unit": "kmpl", "source": "spinny_vdp"},
                },
                "fallback": {
                    "maruti suzuki|swift|petrol": {"value": 22.38, "unit": "kmpl", "source": "spinny_vdp"},
                    "porsche|macan|petrol": {"value": 10.5, "unit": "kmpl", "source": "arai_reference"},
                },
                "evaluated_null": ["bmw|m2|cng"],
            }),
            encoding="utf-8",
        )

        llm_prompts: list[str] = []
        spinny_urls: list[str] = []

        def fake_spinny(url: str, fuel: str) -> tuple[float | None, str | None]:
            spinny_urls.append(url)
            return 22.38, "kmpl"

        def fake_llm(prompt: str) -> str:
            llm_prompts.append(prompt)
            return json.dumps({
                "items": [
                    {"make": "Tata", "model": "Sierra", "fuel": "electric", "value": 500, "unit": "km_range"},
                ]
            })

        conn = connect_postgres(self.db_url, schema=self.schema)
        try:
            res = build_mileage_reference(
                conn, out_path=ref_path, llm_query_fn=fake_llm, spinny_fetch_fn=fake_spinny,
            )
            self.assertEqual(spinny_urls, [])  # cached spinny_vdp skipped
            self.assertEqual(len(llm_prompts), 1)
            self.assertIn("Tata | Sierra | electric", llm_prompts[0])
            self.assertNotIn("Porsche | Macan | petrol", llm_prompts[0])
            self.assertNotIn("BMW | M2 | cng", llm_prompts[0])
            self.assertEqual(res["fallback"]["porsche|macan|petrol"]["value"], 10.5)
            self.assertEqual(res["fallback"]["tata|sierra|electric"]["value"], 500.0)
            self.assertIn("bmw|m2|cng", res["evaluated_null"])

            # Second incremental run with no new models must trigger 0 LLM calls and 0 Spinny calls
            llm_prompts.clear()
            res2 = build_mileage_reference(
                conn, out_path=ref_path, llm_query_fn=fake_llm, spinny_fetch_fn=fake_spinny,
            )
            self.assertEqual(llm_prompts, [])
            self.assertEqual(spinny_urls, [])
            self.assertEqual(res2["fallback"]["tata|sierra|electric"]["value"], 500.0)

            # refresh_ai=True re-evaluates AI + evaluated_null models while still skipping cached spinny_vdp
            llm_prompts.clear()
            build_mileage_reference(
                conn, out_path=ref_path, refresh_ai=True, llm_query_fn=fake_llm, spinny_fetch_fn=fake_spinny,
            )
            self.assertEqual(spinny_urls, [])
            self.assertEqual(len(llm_prompts), 1)
            self.assertIn("Porsche | Macan | petrol", llm_prompts[0])
            self.assertIn("BMW | M2 | cng", llm_prompts[0])
        finally:
            conn.close()

    def test_enrich_many_bounded_window_and_stop_event(self) -> None:
        stop_ev = threading.Event()
        cards = [self._car("bounded_dealer", str(i), 500000 + i * 1000) for i in range(60)]

        class BoundedInterruptScraper(FakeDealerScraper):
            def enrich_listing(self, listing: CarListing) -> CarListing:
                res = super().enrich_listing(listing)
                if len(self.detail_calls) >= 6:
                    stop_ev.set()
                return res

        s = BoundedInterruptScraper("bounded_dealer", cards, {})
        s.stop_event = stop_ev
        s.detail_workers = 4
        try:
            ok, errs = s.enrich_many(cards)
            self.assertEqual(errs, {})
            self.assertGreaterEqual(ok, 6)
            self.assertLess(len(s.detail_calls), 30)
        finally:
            s.close()

    def test_skip_index_flag_and_parallel_pool(self) -> None:
        s1 = FakeDealerScraper("pool_a", [self._car("pool_a", "1", 600000)], {"1": {"transmission": "Manual"}})
        s2 = FakeDealerScraper("pool_b", [self._car("pool_b", "2", 700000)], {"2": {"transmission": "Automatic"}})
        rep = run_etl(
            db_url=self.db_url,
            db_schema=self.schema,
            out_json=self.out_json,
            report_json=self.report_json,
            log_file=self.log_path,
            sites=["pool_a", "pool_b"],
            site_workers=2,
            scrapers={"pool_a": s1, "pool_b": s2},
            rebuild_index=False,
        )
        self.assertEqual(rep["status"], "success")
        self.assertNotIn("indexed_listings", rep)
        conn = connect_postgres(self.db_url, schema=self.schema)
        try:
            has_idx = conn.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'car_search_index'"
            ).fetchone()
            self.assertIsNone(has_idx)
            cnt = conn.execute("SELECT COUNT(*) FROM listings WHERE is_active = 1").fetchone()[0]
            self.assertEqual(cnt, 2)
        finally:
            conn.close()

    def test_cartrade_rto_and_cars24_city_cache(self) -> None:
        from crawlers.cartrade_base import CarTradeExchangeScraper

        class DummyCarTrade(CarTradeExchangeScraper):
            source_name = "dummyct"
            dealer_name = "Dummy CT"
            city_region = "Mumbai"
            base_url = "https://example.com"

        ct = DummyCarTrade(delay=0.0)
        try:
            item_na = self._car("dummyct", "1", 500000)
            ct.parse_detail_page(
                item_na,
                '<section class="vdp_wrapper"><article><ul><li><span>Registration Number</span><strong>Not Available</strong></li></ul></article></section>',
            )
            self.assertIsNone(item_na.rto)

            item_mh = self._car("dummyct", "2", 500000)
            ct.parse_detail_page(
                item_mh,
                '<section class="vdp_wrapper"><article><ul><li><span>Registration Number</span><strong>MH-02-AB-1234</strong></li></ul></article></section>',
            )
            self.assertEqual(item_mh.rto, "MH02")
        finally:
            ct.close()

        cache_path = Path(self.tmpdir.name) / "cars24_cities_cache.json"
        cache_path.write_text(
            json.dumps({"cities": [["2", "New Delhi"], ["4709", "Bangalore"]]}),
            encoding="utf-8",
        )
        c24 = Cars24Scraper(delay=0.0, cities_cache_path=cache_path)
        try:
            discovered = c24._discover_pan_india_cities()
            self.assertEqual(discovered, [("2", "New Delhi"), ("4709", "Bangalore")])
        finally:
            c24.close()

    def test_carwale_partitioned_budget_buckets_dedup(self) -> None:
        from unittest.mock import patch

        from crawlers.carwale import CarWaleScraper, _parse_carwale_emi

        cw = CarWaleScraper(delay=0.0, budget_buckets=("0-3", "3-4"))
        seen_urls: list[str] = []

        def fake_request(method: str, url: str, **_kwargs: Any):
            seen_urls.append(url)
            if "budget=0-3" in url:
                payload = {
                    "stocks": [
                        {"stockId": "cw1", "carName": "2020 Swift", "priceNumeric": "290000"},
                        {"stockId": "cw_shared", "carName": "2021 Baleno", "priceNumeric": "300000"},
                    ],
                    "nextPageUrl": "",
                }
            else:
                payload = {
                    "stocks": [
                        {"stockId": "cw_shared", "carName": "2021 Baleno", "priceNumeric": "300000"},
                        {"stockId": "cw2", "carName": "2022 i20", "priceNumeric": "380000"},
                    ],
                    "nextPageUrl": "",
                }
            return type("Resp", (), {"json": lambda self, p=payload: p})()

        try:
            with patch.object(cw, "request", side_effect=fake_request):
                items = cw.iter_listing_pages()
            self.assertEqual(len(seen_urls), 2)
            self.assertEqual({x.listing_id for x in items}, {"cw1", "cw_shared", "cw2"})
            self.assertEqual(len(items), 3)
        finally:
            cw.close()

    def test_adaptive_rate_backoff_on_403(self) -> None:
        from unittest.mock import patch
        import httpx

        class DummyScraper(BaseDealerScraper):
            source_name = "dummy_rate"
            dealer_name = "Dummy Rate"
            city_region = "India"
            base_url = "https://example.com"
            default_delay = 0.01

            def iter_listing_pages(self) -> list[CarListing]:
                return []

            def parse_detail_page(self, listing: CarListing, html_text: str) -> None:
                pass

        s = DummyScraper(delay=0.01)
        req_obj = httpx.Request("GET", "https://example.com/item/1")
        resp_403 = httpx.Response(403, request=req_obj)
        resp_200 = httpx.Response(200, request=req_obj, text="ok")
        calls = 0

        def fake_req(method: str, url: str, **_kwargs: Any) -> httpx.Response:
            nonlocal calls
            calls += 1
            return resp_403 if calls == 1 else resp_200

        try:
            with patch.object(s.client, "request", side_effect=fake_req), patch.object(
                s.stop_event, "wait", return_value=False
            ):
                out = s.request("GET", "https://example.com/item/1")
            self.assertEqual(out.status_code, 200)
            self.assertEqual(calls, 2)
            self.assertGreaterEqual(s.delay, 0.035)
        finally:
            s.close()


if __name__ == "__main__":
    unittest.main()
