"""Unit and API tests for the AI Car Concierge backend."""

from __future__ import annotations

import asyncio
import json
import os
import unittest
import uuid
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api import app
from backend.config import Settings
from backend.db import DbConnection, connect_postgres
from backend.finance import calculate_emi_breakdown, estimate_monthly_emi
from backend.gateway_client import GatewayClient, _is_claude_5_plus, _split_anthropic_messages
from backend.orchestrator import (
    SYSTEM_PROMPT,
    TOOLS,
    _JSON_PROTOCOL_SUFFIX,
    _compact_car,
    _format_history,
    _parse_action_json,
    stream_chat,
)
from backend.search_engine import SearchFilters, compare_cars, diversify_candidates, encode_ref, get_car_details, merge_filters, search_cars, suggest_similar, summarize_matches
from backend.search_index import normalize_fuel, normalize_model, rebuild_search_index
from backend.state_store import delete_chat_history, get_or_create_session
from etl import init_db


def _create_isolated_schema(db_url: str, prefix: str) -> str:
    schema = f"{prefix}_{uuid.uuid4().hex[:12]}"
    admin = connect_postgres(db_url)
    try:
        admin.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm SCHEMA public")
        admin.execute(f'CREATE SCHEMA "{schema}"')
        admin.commit()
    finally:
        admin.close()
    return schema


def _drop_isolated_schema(db_url: str, schema: str) -> None:
    admin = connect_postgres(db_url)
    try:
        admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin.commit()
    finally:
        admin.close()


def _seed_sample_db(db_url: str, schema: str) -> DbConnection:
    conn = init_db(db_url, schema=schema)
    rows = [
        (
            "jollymotors", "101", "all", "https://www.jollymotors.in/stores/product/101",
            "2021 Hyundai i20 Asta 1.5 CRDi", "Hyundai", "i20", "2021", 2021, 34000,
            "Diesel ", "Manual", None, "1st Owner", 1, "White", "GJ-01", None, None,
            "Comprehensive", None, 845000, "₹8.45 Lakh", 895000, 50000, None,
            "Available", 0, "Ahmedabad, Gujarat", None, None, None,
            "Well maintained diesel hatchback with sunroof and cruise control",
            None, None, None, None, None, "https://example.com/i20.jpg",
            '["https://example.com/i20.jpg"]', '[]', '{"Comfort": ["Sunroof", "Cruise Control"]}',
            '{"Engine": "1493 cc"}', '{}', 1, "active", "h1", "f1",
            "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1
        ),
        (
            "spinny", "202", "all", "https://www.spinny.com/buy-used-cars/202",
            "2022 Hyundai i20 Sportz IVT", "Hyundai", "i20", "2022", 2022, 18500,
            "Petrol", "Automatic", "Hatchback", "1st Owner", 1, "Grey", "DL-03", None, None,
            "Zero Dep", None, 790000, "₹7.90 Lakh", None, None, None,
            "Certified", 1, "Spinny Car Hub, Trillium Avenue, Gurgaon", None, None, None,
            "Automatic hatchback in Delhi NCR", None, None, None, None, None,
            "https://example.com/i20-auto.jpg", '[]', '["1 Year Warranty"]', '{}', '{}', '{}',
            1, "active", "h2", "f2",
            "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1
        ),
        (
            "kamdhenucars", "303", "all", "https://kamdhenucars.com/car/303",
            "2019 Maruti Suzuki Swift VDI", "Maruti", "Swift", "2019", 2019, 52000,
            "Diesel", "Manual", None, "1st Owner", 1, "Red", "GJ-01", None, None,
            None, None, 480000, "₹4.80 Lakh", None, None, None,
            "Available", 0, "Ahmedabad, Gujarat", None, None, None,
            "Compact diesel hatchback", None, None, None, None, None,
            None, '[]', '[]', '{}', '{}', '{}',
            1, "active", "h3", "f3",
            "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1
        ),
        (
            "autobest", "404", "all", "https://autobest.co.in/car/404",
            "2023 Mercedes-Benz GLC 220d", "Mercedes", "GLC", "2023", 2023, 12000,
            "Diesel", "9G-TRONIC Automatic Transmission", "Suv", "1st Owner", 1, "Black", "DL-01", None, None,
            None, None, 6200000, "₹62 Lakh", None, None, None,
            "Sold", 0, "RAJOURI GARDEN, New Delhi, Delhi NCR", None, None, None,
            "Sold luxury SUV", None, None, None, None, None,
            None, '[]', '[]', '{}', '{}', '{}',
            1, "active", "h4", "f4",
            "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1
        ),
    ]
    conn.executemany(
        """
        INSERT INTO listings (
            source, listing_id, segment, url, title, make, model, make_month_year,
            year, kms, fuel_type, transmission, body_type, ownership, owner_number,
            color, rto, registration_number, registration_type, insurance_type,
            insurance_validity, price_inr, price_raw, market_price_inr, savings_inr,
            emi_inr, status, is_certified, location, brand_id, shortlisted_count,
            dealer_last_updated, description, warranty, modifications, video_url,
            contact_phone, whatsapp_url, image_url, gallery_images_json, benefits_json,
            features_json, specs_json, raw_card_json, is_active, etl_state, card_hash,
            full_hash, first_seen_at, last_seen_at, updated_at, removed_at,
            details_fetched_at, last_run_id
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        rows,
    )
    conn.commit()
    rebuild_search_index(conn)
    return conn


class TestBackendSearchAndFinance(unittest.TestCase):
    def setUp(self) -> None:
        self.db_url = os.getenv(
            "DATABASE_URL", "postgresql://carvault:carvault@127.0.0.1:5432/carvault"
        ).strip()
        self.schema = _create_isolated_schema(self.db_url, "test_be")
        self.conn = _seed_sample_db(self.db_url, self.schema)

    def tearDown(self) -> None:
        self.conn.close()
        _drop_isolated_schema(self.db_url, self.schema)

    def test_normalization_and_sold_exclusion(self) -> None:
        res = search_cars(self.conn, SearchFilters())
        self.assertEqual(res["total_matches"], 3)  # Sold Mercedes excluded by default
        refs = {c["ref"] for c in res["items"]}
        self.assertNotIn(encode_ref("autobest:404"), refs)

        # Backfilled body_type on NULL rows (i20 -> hatchback, Swift -> hatchback)
        hb = search_cars(self.conn, SearchFilters(body_types=["hatchback"], fuels=["diesel"]))
        self.assertEqual(hb["total_matches"], 2)

        # Metro expansion: Delhi NCR matches Gurgaon, and real source/location/url are returned
        ncr = search_cars(self.conn, SearchFilters(cities=["Delhi NCR"]))
        self.assertEqual([c["ref"] for c in ncr["items"]], ["spinny:202"])
        self.assertEqual(ncr["items"][0]["location"], "Spinny Car Hub, Trillium Avenue, Gurgaon")
        self.assertEqual(ncr["items"][0]["url"], "https://www.spinny.com/buy-used-cars/202")
        self.assertEqual(ncr["items"][0]["source"], "spinny")

        details = get_car_details(self.conn, ["spinny:202"])
        self.assertEqual(len(details), 1)
        self.assertEqual(details[0]["url"], "https://www.spinny.com/buy-used-cars/202")

        # Full state name in rto_states maps to 2-letter RTO prefix (e.g. Gujarat -> GJ)
        gj_cars = search_cars(self.conn, SearchFilters(rto_states=["Gujarat"]))
        self.assertGreaterEqual(gj_cars["total_matches"], 1)

    def test_budget_ambiguity_under_10k_and_relaxation(self) -> None:
        amb = search_cars(self.conn, SearchFilters(fuels=["diesel"], body_types=["hatchback"], max_price_inr=10000))
        self.assertEqual(amb["total_matches"], 0)
        self.assertTrue(amb["ambiguity_flags"])
        flag = amb["ambiguity_flags"][0]
        self.assertEqual(flag["type"], "possible_emi_vs_lakh")
        self.assertEqual(flag["emi_option"]["match_count"], 1)   # Swift 4.8L -> ~₹8.1k/mo EMI
        self.assertEqual(flag["lakh_option"]["match_count"], 2)  # Both under 10L
        self.assertTrue(any(r["action"] == "drop_fuel" or r["action"] == "drop_body_type" or r["action"] == "expand_budget_25pct" for r in amb["relaxations"]) or amb["total_matches"] == 0)

    def test_fts_and_followup_merge_and_compare(self) -> None:
        fts_res = search_cars(self.conn, SearchFilters(text_query="sunroof"))
        self.assertEqual([c["ref"] for c in fts_res["items"]], [encode_ref("jollymotors:101")])

        # Prefix search ("sunr" -> sunroof) and fuzzy typo search ("hyundia" -> Hyundai)
        prefix_res = search_cars(self.conn, SearchFilters(text_query="sunr"))
        self.assertEqual([c["ref"] for c in prefix_res["items"]], [encode_ref("jollymotors:101")])
        fuzzy_res = search_cars(self.conn, SearchFilters(text_query="hyundia"))
        self.assertEqual(fuzzy_res["total_matches"], 2)

        f1 = SearchFilters(models=["i20"])
        f2 = merge_filters(f1, {"transmissions": ["automatic"]})
        res2 = search_cars(self.conn, f2)
        self.assertEqual([c["ref"] for c in res2["items"]], [encode_ref("spinny:202")])

        cmp_res = compare_cars(self.conn, ["jollymotors:101", "spinny:202"])
        self.assertEqual(cmp_res["highlights"]["lowest_price_ref"], encode_ref("spinny:202"))
        self.assertEqual(cmp_res["highlights"]["newest_year_ref"], encode_ref("spinny:202"))
        self.assertEqual(cmp_res["highlights"]["lowest_kms_ref"], encode_ref("spinny:202"))

        sim = suggest_similar(self.conn, "jollymotors:101")
        self.assertTrue(any(c["ref"] == encode_ref("spinny:202") for c in sim))

    def test_emi_math(self) -> None:
        emi = estimate_monthly_emi(1000000, down_payment_inr=200000, annual_rate_pct=10.0, tenure_months=60)
        self.assertTrue(16500 <= emi <= 17500)
        bd = calculate_emi_breakdown(1000000, down_payment_inr=200000, annual_rate_pct=10.0, tenure_months=60)
        self.assertEqual(bd["loan_amount_inr"], 800000)

    def test_fastapi_endpoints_and_phase4_features(self) -> None:
        cohort_rows = [
            (
                "spinny", "c1", "all", "https://www.spinny.com/buy-used-cars/c1",
                "2021 Honda City VX CVT", "Honda", "City", "2021", 2021, 25000,
                "Petrol", "Automatic", "Sedan", "1st Owner", 1, "White", "DL-01", None, None,
                None, None, 800000, "₹8.00 Lakh", 900000, 100000, None,
                "Available", 1, "Delhi", None, None, None,
                "Great deal Honda City", None, None, None, None, None, None, '[]', '[]', '{}', '{}', '{}',
                1, "active", "hc1", "fc1",
                "2026-01-02T00:00:00Z", "2026-01-02T00:00:00Z", "2026-01-02T00:00:00Z", None, "2026-01-02T00:00:00Z", 1
            ),
            (
                "cars24", "c2", "all", "https://www.cars24.com/c2",
                "2021 Honda City ZX CVT", "Honda", "City", "2021", 2021, 31000,
                "Petrol", "Automatic", "Sedan", "1st Owner", 1, "Silver", "DL-02", None, None,
                None, None, 1000000, "₹10.00 Lakh", None, None, None,
                "Available", 1, "Delhi", None, None, None,
                "Median priced City", None, None, None, None, None, None, '[]', '[]', '{}', '{}', '{}',
                1, "active", "hc2", "fc2",
                "2026-01-02T00:00:00Z", "2026-01-02T00:00:00Z", "2026-01-02T00:00:00Z", None, "2026-01-02T00:00:00Z", 1
            ),
            (
                "carstreet", "c3", "all", "https://carstreet.example/c3",
                "2021 Honda City V MT", "Honda", "City", "2021", 2021, 19000,
                "Petrol", "Manual", "Sedan", "1st Owner", 1, "Red", "MH-01", None, None,
                None, None, 1200000, "₹12.00 Lakh", None, None, None,
                "Available", 0, "Mumbai", None, None, None,
                "Premium priced City", None, None, None, None, None, None, '[]', '[]', '{}', '{}', '{}',
                1, "active", "hc3", "fc3",
                "2026-01-02T00:00:00Z", "2026-01-02T00:00:00Z", "2026-01-02T00:00:00Z", None, "2026-01-02T00:00:00Z", 1
            ),
        ]
        self.conn.executemany(
            """
            INSERT INTO listings (
                source, listing_id, segment, url, title, make, model, make_month_year,
                year, kms, fuel_type, transmission, body_type, ownership, owner_number,
                color, rto, registration_number, registration_type, insurance_type,
                insurance_validity, price_inr, price_raw, market_price_inr, savings_inr,
                emi_inr, status, is_certified, location, brand_id, shortlisted_count,
                dealer_last_updated, description, warranty, modifications, video_url,
                contact_phone, whatsapp_url, image_url, gallery_images_json, benefits_json,
                features_json, specs_json, raw_card_json, is_active, etl_state, card_hash,
                full_hash, first_seen_at, last_seen_at, updated_at, removed_at,
                details_fetched_at, last_run_id
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            cohort_rows,
        )
        self.conn.commit()
        rebuild_search_index(self.conn)

        def _test_conn() -> DbConnection:
            return connect_postgres(self.db_url, schema=self.schema)

        with patch("backend.api._get_conn", side_effect=_test_conn):
            with TestClient(app) as client:
                h = client.get("/api/health")
                self.assertEqual(h.status_code, 200)
                self.assertEqual(h.json()["db_engine"], "postgresql")
                self.assertEqual(h.json()["indexed_listings"], 7)

                deals = client.get("/api/cars?great_deals_only=true&sort_by=deal_desc")
                self.assertEqual(deals.status_code, 200)
                deal_items = deals.json()["items"]
                self.assertTrue(any(c["ref"] == "spinny:c1" and c["deal_badge"] == "Great Deal" for c in deal_items))
                c1_item = next(c for c in deal_items if c["ref"] == "spinny:c1")
                self.assertEqual(c1_item["cohort_median_inr"], 1000000)
                self.assertEqual(c1_item["price_vs_market_pct"], -20.0)
                self.assertEqual(c1_item["cohort_size"], 3)

                hl = client.get("/api/highlights")
                self.assertEqual(hl.status_code, 200)
                hl_body = hl.json()
                self.assertTrue(any(c["ref"] == "spinny:c1" for c in hl_body["great_deals"]))
                self.assertTrue(any(c["ref"] == "spinny:c1" for c in hl_body["price_drops"]))
                self.assertEqual(hl_body["stats"]["db_engine"], "postgresql")

                sim_same = client.get("/api/cars/spinny/c1/similar?same_city=true")
                self.assertEqual(sim_same.status_code, 200)
                self.assertTrue(all(c["ref"] != "spinny:c1" for c in sim_same.json()["items"]))
                self.assertTrue(any(c["ref"] == "cars24:c2" for c in sim_same.json()["items"]))

                tog1 = client.post("/api/sessions/sess-phase4/shortlist/toggle", json={"ref": "spinny:c1"})
                self.assertEqual(tog1.status_code, 200)
                self.assertTrue(tog1.json()["saved"])
                self.assertEqual(tog1.json()["refs"], ["spinny:c1"])

                got = client.get("/api/sessions/sess-phase4/shortlist")
                self.assertEqual(got.status_code, 200)
                self.assertEqual(got.json()["items"][0]["ref"], "spinny:c1")

                tog2 = client.post("/api/sessions/sess-phase4/shortlist/toggle", json={"ref": "spinny:c1"})
                self.assertEqual(tog2.status_code, 200)
                self.assertFalse(tog2.json()["saved"])
                self.assertEqual(tog2.json()["refs"], [])

    def test_inactive_details_rto_tg_non_car_and_disjunctive_facets(self) -> None:
        # Insert an inactive listing (absent from car_search_index), a Telangana TG listing,
        # a state-name RTO listing, a City Sport with NULL body_type, a C220d, and a Ducati bike.
        extra_rows = [
            (
                "spinny", "999", "all", "https://www.spinny.com/buy-used-cars/999",
                "2020 Honda City Sport", "Honda", "City", "2020", 2020, 41000,
                "Petrol", "Manual", None, "1st Owner", 1, "White", "TG-09", None, None,
                None, None, 710000, "₹7.10 Lakh", None, None, None,
                "Available", 0, "Hyderabad", None, None, None,
                "Clean City", None, None, None, None, None, None, '[]', '[]', '{}', '{}', '{}',
                0, "removed", "hx1", "fx1",
                "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z", "2026-01-01T00:00:00Z", 1
            ),
            (
                "cars24", "888", "all", "https://www.cars24.com/888",
                "2024 Honda City Sport", "Honda", "City", "2024", 2024, 9000,
                None, "Manual", None, "1st Owner", 1, "Silver", "TG-15", None, None,
                None, None, 1150000, "₹11.50 Lakh", None, None, None,
                "Available", 1, "Hyderabad", None, None, None,
                "Telangana TG plate", None, None, None, None, None, None, '[]', '[]', '{}', '{}', '{}',
                1, "active", "hx2", "fx2",
                "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1
            ),
            (
                "bigboytoyz", "777", "used", "https://www.bigboytoyz.com/777",
                "2021 Mercedes- Benz C220d", "Mercedes-", "Benz", "2021", 2021, 15000,
                None, None, None, "1st Owner", 1, "Black", "Maharashtra", None, None,
                None, None, 4200000, "₹42 Lakh", None, None, None,
                "Available", 0, "Maharashtra", None, None, None,
                "Luxury sedan", None, None, None, None, None, None, '[]', '[]', '{}', '{"Fuel Type": "Diesel"}', '{}',
                1, "active", "hx3", "fx3",
                "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1
            ),
            (
                "bigboytoyz", "666", "used", "https://www.bigboytoyz.com/666",
                "Ducati Panigale V4", "Ducati", "Panigale", "2024", 2024, 1200,
                "Petrol", "Manual", "Sports Bike", "1st Owner", 1, "Red", "TN", None, None,
                None, None, 2500000, "₹25 Lakh", None, None, None,
                "Available", 0, "TN", None, None, None,
                "Superbike", None, None, None, None, None, None, '[]', '[]', '{}', '{}', '{}',
                1, "active", "hx4", "fx4",
                "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1
            ),
        ]
        self.conn.executemany(
            """
            INSERT INTO listings (
                source, listing_id, segment, url, title, make, model, make_month_year,
                year, kms, fuel_type, transmission, body_type, ownership, owner_number,
                color, rto, registration_number, registration_type, insurance_type,
                insurance_validity, price_inr, price_raw, market_price_inr, savings_inr,
                emi_inr, status, is_certified, location, brand_id, shortlisted_count,
                dealer_last_updated, description, warranty, modifications, video_url,
                contact_phone, whatsapp_url, image_url, gallery_images_json, benefits_json,
                features_json, specs_json, raw_card_json, is_active, etl_state, card_hash,
                full_hash, first_seen_at, last_seen_at, updated_at, removed_at,
                details_fetched_at, last_run_id
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            extra_rows,
        )
        self.conn.commit()
        rebuild_search_index(self.conn)

        # 1. Inactive listing detail lookup must not return ref='None:None' or lose price/year/kms
        inactive_det = get_car_details(self.conn, ["spinny:999"])
        self.assertEqual(len(inactive_det), 1)
        self.assertEqual(inactive_det[0]["ref"], "spinny:999")
        self.assertEqual(inactive_det[0]["price_inr"], 710000)
        self.assertEqual(inactive_det[0]["year"], 2020)
        self.assertFalse(inactive_det[0]["is_active"])

        # 2. Ducati bike excluded from index
        bike_res = search_cars(self.conn, SearchFilters(text_query="Panigale"))
        self.assertEqual(bike_res["total_matches"], 0)

        # 3. Telangana matches TG plate; Maharashtra state-name RTO maps to MH
        tg_res = search_cars(self.conn, SearchFilters(rto_states=["Telangana"]))
        self.assertEqual([c["ref"] for c in tg_res["items"]], ["cars24:888"])
        mh_res = search_cars(self.conn, SearchFilters(rto_states=["Maharashtra"]))
        self.assertEqual([c["ref"] for c in mh_res["items"]], ["bigboytoyz:777"])
        self.assertEqual(mh_res["items"][0]["make"], "Mercedes-Benz")
        self.assertEqual(mh_res["items"][0]["fuel_type"], "diesel")
        self.assertEqual(mh_res["items"][0]["transmission"], "automatic")

        # 4. City Sport maps to sedan (not suv via 'sport')
        self.assertEqual(tg_res["items"][0]["body_type"], "sedan")

        # 5. Disjunctive faceting preserves petrol count even when filtering by diesel
        diesel_res = search_cars(self.conn, SearchFilters(fuels=["diesel"]))
        fuel_vals = {f["value"] for f in diesel_res["facets"]["fuels"]}
        self.assertIn("diesel", fuel_vals)
        self.assertIn("petrol", fuel_vals)

        # 6. Legacy ref passed to suggest_similar excludes itself
        sim_legacy = suggest_similar(self.conn, "hub-01:202")
        self.assertFalse(any(c["ref"] == "spinny:202" for c in sim_legacy))


class _StubGateway:
    def __init__(self, responses: list[str], stream_chunks: list[str] | None = None) -> None:
        self._responses = list(responses)
        self._stream_chunks = stream_chunks or ["Final **Markdown** summary."]
        self.calls: list[list[dict[str, str]]] = []

    async def chat_completion(self, messages, **_kwargs):
        self.calls.append(messages)
        content = self._responses.pop(0)
        return {"choices": [{"message": {"content": content}}]}

    async def stream_chat_completion(self, messages, **_kwargs):
        self.calls.append(messages)
        for chunk in self._stream_chunks:
            yield chunk


class TestOrchestratorPromptsAndLoop(unittest.TestCase):
    def setUp(self) -> None:
        self.db_url = os.getenv(
            "DATABASE_URL", "postgresql://carvault:carvault@127.0.0.1:5432/carvault"
        ).strip()
        self.schema = _create_isolated_schema(self.db_url, "test_orch")
        self.conn = _seed_sample_db(self.db_url, self.schema)

    def tearDown(self) -> None:
        self.conn.close()
        _drop_isolated_schema(self.db_url, self.schema)

    def test_prompt_schema_and_helpers(self) -> None:
        full_json_prompt = SYSTEM_PROMPT + _JSON_PROTOCOL_SUFFIX
        for token in ("min_efficiency", "efficiency_desc", "max_year", "great_deals_only", "deal_desc", "final_answer"):
            self.assertIn(token, full_json_prompt)
        search_props = TOOLS[0]["function"]["parameters"]["properties"]["filter_patch"]["properties"]
        self.assertIn("min_efficiency", search_props)
        self.assertIn("max_year", search_props)
        self.assertIn("great_deals_only", search_props)
        self.assertIn("SELLER TRANSPARENCY", SYSTEM_PROMPT)

        compact = _compact_car(
            {
                "ref": "spinny:1",
                "source": "spinny",
                "url": "https://www.spinny.com/1",
                "title": "2022 Swift",
                "dealer_type": "aggregator",
                "efficiency_value": 22.38,
                "efficiency_unit": "kmpl",
                "savings_inr": 0,
                "city": None,
            },
            0,
        )
        self.assertEqual(compact["efficiency_value"], 22.38)
        self.assertEqual(compact["efficiency_unit"], "kmpl")
        self.assertEqual(compact["seller_type"], "National Hub")
        self.assertEqual(compact["source"], "spinny")
        self.assertEqual(compact["url"], "https://www.spinny.com/1")
        self.assertNotIn("city", compact)
        self.assertNotIn("savings_inr", compact)

        parsed = _parse_action_json('```json\n{"action": "final_answer", "reply": "ok"}\n```')
        self.assertEqual(parsed, {"action": "final_answer", "reply": "ok"})

        parsed_trailing = _parse_action_json(
            '{"action": "search_inventory", "args": {"reset_filters": true, "filter_patch": {"models": ["i20 N Line"]}}}\nugh'
        )
        self.assertEqual(parsed_trailing["action"], "search_inventory")
        self.assertEqual(parsed_trailing["args"]["filter_patch"]["models"], ["i20 N Line"])

    def test_anthropic_payload_formatting(self) -> None:
        sys_blocks, turns = _split_anthropic_messages(
            [
                {"role": "system", "content": "sys1"},
                {"role": "user", "content": "u1"},
                {"role": "user", "content": "u2"},
                {"role": "assistant", "content": "a1"},
            ]
        )
        self.assertEqual(sys_blocks[0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(len(turns), 2)
        self.assertEqual(turns[0]["role"], "user")
        self.assertEqual(turns[0]["content"], [{"type": "text", "text": "u1"}, {"type": "text", "text": "u2"}])

        gw = GatewayClient(Settings(anthropic_api_key="sk-ant-test", anthropic_model="claude-haiku-5-5"))
        payload = gw._build_anthropic_payload(
            [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}],
            model=None,
            tools=TOOLS,
            temperature=0.2,
            max_tokens=1024,
            stream=False,
        )
        self.assertEqual(payload["model"], "claude-haiku-5-5")
        self.assertEqual(payload["thinking"], {"type": "disabled"})
        self.assertNotIn("temperature", payload)
        self.assertEqual(len(payload["tools"]), len(TOOLS))
        self.assertEqual(payload["tools"][-1]["cache_control"], {"type": "ephemeral"})
        asyncio.run(gw.close())

        self.assertTrue(_is_claude_5_plus("claude-haiku-5-5"))
        self.assertFalse(_is_claude_5_plus("claude-3-5-sonnet-20241022"))
        self.assertFalse(_is_claude_5_plus("claude-sonnet-4-5"))

    def test_anthropic_max_rounds_passes_tools_to_stream_and_session_delete(self) -> None:
        class _LoopAnthropicStub:
            def __init__(self) -> None:
                self.stream_tools: list[Any] = []

            def _use_anthropic(self, _api_key=None) -> bool:
                return True

            async def chat_completion(self, _messages, **_kwargs):
                return {
                    "choices": [
                        {
                            "message": {
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "toolu_loop",
                                        "type": "function",
                                        "function": {
                                            "name": "search_inventory",
                                            "arguments": {"filter_patch": {"fuels": ["diesel"]}},
                                        },
                                    }
                                ],
                            }
                        }
                    ],
                    "anthropic_content": [
                        {
                            "type": "tool_use",
                            "id": "toolu_loop",
                            "name": "search_inventory",
                            "input": {"filter_patch": {"fuels": ["diesel"]}},
                        }
                    ],
                }

            async def stream_chat_completion(self, _messages, **kwargs):
                self.stream_tools.append(kwargs.get("tools"))
                yield "Synthesized answer."

        stub = _LoopAnthropicStub()

        async def _collect() -> list[str]:
            return [
                ev
                async for ev in stream_chat(
                    conn=self.conn,
                    gateway=stub,  # type: ignore[arg-type]
                    session_id=None,
                    user_message="diesel cars",
                )
            ]

        joined = "".join(asyncio.run(_collect()))
        self.assertIn("Synthesized answer.", joined)
        self.assertEqual(len(stub.stream_tools), 1)
        self.assertIsNotNone(stub.stream_tools[0])

        sess = get_or_create_session(self.conn, "only-session-row")
        self.assertTrue(delete_chat_history(self.conn, sess["session_id"]))

    def test_anthropic_native_tool_use_loop(self) -> None:
        class _AnthropicStub:
            def __init__(self) -> None:
                self.calls: list[list[dict]] = []
                self._step = 0

            def _use_anthropic(self, _api_key=None) -> bool:
                return True

            async def chat_completion(self, messages, **_kwargs):
                self.calls.append(messages)
                self._step += 1
                if self._step == 1:
                    return {
                        "choices": [
                            {
                                "message": {
                                    "content": "",
                                    "tool_calls": [
                                        {
                                            "id": "toolu_1",
                                            "type": "function",
                                            "function": {
                                                "name": "search_inventory",
                                                "arguments": {"reset_filters": True, "filter_patch": {"fuels": ["diesel"]}},
                                            },
                                        }
                                    ],
                                }
                            }
                        ],
                        "anthropic_content": [
                            {"type": "tool_use", "id": "toolu_1", "name": "search_inventory", "input": {"reset_filters": True, "filter_patch": {"fuels": ["diesel"]}}}
                        ],
                    }
                return {"choices": [{"message": {"content": "Found **2** diesel options.", "tool_calls": []}}]}

        stub = _AnthropicStub()

        async def _collect() -> list[str]:
            return [
                ev
                async for ev in stream_chat(
                    conn=self.conn,
                    gateway=stub,  # type: ignore[arg-type]
                    session_id=None,
                    user_message="diesel cars",
                )
            ]

        events = asyncio.run(_collect())
        joined = "".join(events)
        self.assertIn("event: state", joined)
        self.assertIn("Found **2** diesel options.", joined)
        self.assertEqual(stub.calls[1][-1]["role"], "user")
        self.assertEqual(stub.calls[1][-1]["content"][0]["type"], "tool_result")
        self.assertEqual(stub.calls[1][-1]["content"][0]["tool_use_id"], "toolu_1")

    def test_ask_user_questions_emits_questions_sse(self) -> None:
        class _QuestionStub:
            def __init__(self) -> None:
                self._step = 0

            def _use_anthropic(self, _api_key=None) -> bool:
                return True

            async def chat_completion(self, _messages, **_kwargs):
                self._step += 1
                if self._step == 1:
                    return {
                        "choices": [
                            {
                                "message": {
                                    "content": "",
                                    "tool_calls": [
                                        {
                                            "id": "toolu_q1",
                                            "type": "function",
                                            "function": {
                                                "name": "ask_user_questions",
                                                "arguments": {
                                                    "questions": [
                                                        {
                                                            "id": "budget",
                                                            "question": "What budget range works best?",
                                                            "options": [
                                                                {"label": "Under ₹8 L"},
                                                                {"label": "₹8 L – ₹15 L"},
                                                            ],
                                                        }
                                                    ]
                                                },
                                            },
                                        }
                                    ],
                                }
                            }
                        ],
                        "anthropic_content": [
                            {
                                "type": "tool_use",
                                "id": "toolu_q1",
                                "name": "ask_user_questions",
                                "input": {
                                    "questions": [
                                        {
                                            "id": "budget",
                                            "question": "What budget range works best?",
                                            "options": [{"label": "Under ₹8 L"}, {"label": "₹8 L – ₹15 L"}],
                                        }
                                    ]
                                },
                            }
                        ],
                    }
                return {"choices": [{"message": {"content": "Pick your preferred budget below.", "tool_calls": []}}]}

        async def _collect() -> list[str]:
            return [
                ev
                async for ev in stream_chat(
                    conn=self.conn,
                    gateway=_QuestionStub(),  # type: ignore[arg-type]
                    session_id=None,
                    user_message="help me buy a car",
                )
            ]

        joined = "".join(asyncio.run(_collect()))
        self.assertIn("event: questions", joined)
        self.assertIn("What budget range works best?", joined)
        self.assertIn("Under ₹8 L", joined)

    def test_focused_ref_injected_into_context(self) -> None:
        captured: list[list[dict]] = []

        class _FocusedStub:
            def _use_anthropic(self, _api_key=None) -> bool:
                return True

            async def chat_completion(self, messages, **_kwargs):
                captured.append(messages)
                return {"choices": [{"message": {"content": "Details confirmed.", "tool_calls": []}}]}

        async def _collect() -> list[str]:
            return [
                ev
                async for ev in stream_chat(
                    conn=self.conn,
                    gateway=_FocusedStub(),  # type: ignore[arg-type]
                    session_id=None,
                    user_message="Is this price fair?",
                    focused_ref=encode_ref("jollymotors:101"),
                )
            ]

        asyncio.run(_collect())
        sys_msg = captured[0][0]["content"]
        self.assertIn("focused_car=", sys_msg)
        self.assertIn("2021 Hyundai i20 Asta 1.5 CRDi", sys_msg)

    def test_stream_chat_tool_round_and_invalid_args_resilience(self) -> None:
        gw = _StubGateway(
            responses=[
                '```json\n{"action": "search_inventory", "args": {"filter_patch": {"fuels": ["diesel"], "min_efficiency": 10}}}\n```',
                '{"action": "calculate_emi_estimate", "args": {}}',
                '{"action": "final_answer", "args": {}, "reply": "Found **1** option."}',
            ]
        )

        async def _collect() -> list[str]:
            return [
                ev
                async for ev in stream_chat(
                    conn=self.conn,
                    gateway=gw,  # type: ignore[arg-type]
                    session_id=None,
                    user_message="diesel cars with good mileage",
                )
            ]

        events = asyncio.run(_collect())
        joined = "".join(events)
        self.assertIn("event: state", joined)
        self.assertIn("Found **1** option.", joined)
        # First round saw a single system message (SYSTEM_PROMPT + [SESSION CONTEXT])
        self.assertEqual(gw.calls[0][0]["role"], "system")
        # Tool error for missing price_inr was passed back gracefully rather than crashing
        self.assertIn("Invalid calculate_emi_estimate args", gw.calls[2][-1]["content"])

    def test_fallback_stream_uses_user_role_not_trailing_system(self) -> None:
        gw = _StubGateway(
            responses=[
                '{"action": "search_inventory", "args": {"filter_patch": {"fuels": ["diesel"]}}}',
                '{"action": "search_inventory", "args": {"filter_patch": {"fuels": ["diesel"]}}}',
                '{"action": "search_inventory", "args": {"filter_patch": {"fuels": ["diesel"]}}}',
                '{"action": "search_inventory", "args": {"filter_patch": {"fuels": ["diesel"]}}}',
            ],
            stream_chunks=["Top ", "pick!"],
        )

        async def _collect() -> list[str]:
            return [
                ev
                async for ev in stream_chat(
                    conn=self.conn,
                    gateway=gw,  # type: ignore[arg-type]
                    session_id=None,
                    user_message="show diesel cars",
                )
            ]

        events = asyncio.run(_collect())
        joined = "".join(events)
        self.assertIn('"text": "Top "', joined)
        self.assertIn('"text": "pick!"', joined)
        # Final streaming call must have only 1 system message (at index 0) and end with a user synthesis instruction
        final_msgs = gw.calls[-1]
        self.assertEqual(sum(1 for m in final_msgs if m["role"] == "system"), 1)
        self.assertEqual(final_msgs[-1]["role"], "user")

    def test_chat_history_table_and_api(self) -> None:
        gw = _StubGateway(
            responses=[
                '{"action": "search_inventory", "args": {"filter_patch": {"fuels": ["diesel"]}}}',
                '{"action": "final_answer", "args": {}, "reply": "Here is your diesel option."}',
            ]
        )

        async def _collect() -> list[str]:
            return [
                ev
                async for ev in stream_chat(
                    conn=self.conn,
                    gateway=gw,  # type: ignore[arg-type]
                    session_id=None,
                    user_message="diesel hatchbacks under 10L",
                )
            ]

        events = asyncio.run(_collect())
        session_ev = next(line for line in events if "event: session" in line)
        sid = json.loads(session_ev.split("data:", 1)[1].strip())["session_id"]

        rows = self.conn.execute(
            "SELECT role, content, candidates_json, total_matches FROM chat_history WHERE session_id = ? ORDER BY id ASC",
            (sid,),
        ).fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["role"], "user")
        self.assertEqual(rows[0]["content"], "diesel hatchbacks under 10L")
        self.assertEqual(rows[1]["role"], "assistant")
        self.assertEqual(rows[1]["content"], "Here is your diesel option.")
        self.assertGreaterEqual(len(json.loads(rows[1]["candidates_json"])), 1)
        self.assertGreaterEqual(rows[1]["total_matches"], 1)

        def _test_conn() -> DbConnection:
            return connect_postgres(self.db_url, schema=self.schema)

        with patch("backend.api._get_conn", side_effect=_test_conn):
            with TestClient(app) as client:
                lst = client.get("/api/history")
                self.assertEqual(lst.status_code, 200)
                items = lst.json()["items"]
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["session_id"], sid)
                self.assertEqual(items[0]["turn_count"], 2)

                thread = client.get(f"/api/history/{sid}")
                self.assertEqual(thread.status_code, 200)
                body = thread.json()
                self.assertEqual(body["session_id"], sid)
                self.assertEqual(len(body["turns"]), 2)
                self.assertEqual(body["turns"][1]["candidates"][0]["title"], "2021 Hyundai i20 Asta 1.5 CRDi")

                deleted = client.delete(f"/api/history/{sid}")
                self.assertEqual(deleted.status_code, 200)
                self.assertTrue(deleted.json()["deleted"])
                self.assertEqual(client.get(f"/api/history/{sid}").status_code, 404)
                self.assertEqual(client.get("/api/history").json()["items"], [])

    def test_cross_source_dedup_and_dual_mileage(self) -> None:
        # Insert duplicate Creta listed on both carstreet (local) and carwale (aggregator) with same unmasked reg,
        # plus dual ARAI + User Reported mileage in specs_json.
        self.conn.executemany(
            """
            INSERT INTO listings (
                source, listing_id, segment, url, title, make, model, make_month_year,
                year, kms, fuel_type, transmission, body_type, ownership, owner_number,
                color, rto, registration_number, registration_type, insurance_type,
                insurance_validity, price_inr, price_raw, market_price_inr, savings_inr,
                emi_inr, status, is_certified, location, brand_id, shortlisted_count,
                dealer_last_updated, description, warranty, modifications, video_url,
                contact_phone, whatsapp_url, image_url, gallery_images_json, benefits_json,
                features_json, specs_json, raw_card_json, is_active, etl_state, card_hash,
                full_hash, first_seen_at, last_seen_at, updated_at, removed_at,
                details_fetched_at, last_run_id
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            [
                (
                    "carstreet", "cs999", "all", "https://carstreet.example/cs999",
                    "2021 Hyundai Creta SX 1.5 Diesel", "Hyundai", "Creta", "2021", 2021, 31000,
                    "Diesel", "Manual", "SUV", "1st Owner", 1, "White", "DL-10", "DL10CN9614",
                    None, None, None, 1180000, "₹11.80 L", None, None, None, "Available", 0,
                    "New Delhi", None, None, None, "Direct showroom Creta", None, None, None, None,
                    None, "https://example.com/cs.jpg", '[]', '[]', '{}',
                    json.dumps({"ARAI Mileage": "21.4 kmpl", "User Reported Mileage": "18.5 kmpl"}),
                    '{}', 1, "active", "hc1", "hf1",
                    "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1,
                ),
                (
                    "carwale", "cw999", "all", "https://www.carwale.com/used/delhi/hyundai-creta/cw999/",
                    "2021 Hyundai Creta SX 1.5 Diesel", "Hyundai", "Creta", "2021", 2021, 31000,
                    "Diesel", "Manual", "SUV", "1st Owner", 1, "White", "DL10", "DL 10 CN 9614",
                    None, None, None, 1175000, "₹11.75 L", None, None, None, "Available", 0,
                    "Karol Bagh, Delhi", None, None, None, "CarWale Creta", None, None, None, None,
                    None, "https://example.com/cw.jpg", '[]', '[]', '{}',
                    json.dumps({"ARAI Mileage": "21.4 kmpl", "User Reported Mileage": "18.5 kmpl"}),
                    '{}', 1, "active", "hc2", "hf2",
                    "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1,
                ),
            ],
        )
        self.conn.commit()
        rebuild_search_index(self.conn)

        # Deduplicated search returns only 1 Creta (local showroom preferred), with also_listed_on pointing to CarWale
        res = search_cars(self.conn, SearchFilters(models=["Creta"]))
        self.assertEqual(res["total_matches"], 1)
        creta = res["items"][0]
        self.assertEqual(creta["source"], "carstreet")
        self.assertEqual(creta["canonical_reg_no"], "DL10CN9614")
        self.assertEqual(len(creta["also_listed_on"]), 1)
        self.assertEqual(creta["also_listed_on"][0]["source"], "carwale")
        self.assertEqual(creta["arai_efficiency_value"], 21.4)
        self.assertEqual(creta["user_efficiency_value"], 18.5)

        # Filter & sort by user-reported real-world mileage + verify compact AI agent payload
        res_u = search_cars(self.conn, SearchFilters(min_user_efficiency=18.0, sort_by="user_efficiency_desc"))
        self.assertEqual(res_u["total_matches"], 1)
        compact = _compact_car(res_u["items"][0], 0)
        self.assertEqual(compact["arai_efficiency_value"], 21.4)
        self.assertEqual(compact["user_efficiency_value"], 18.5)
        self.assertEqual(len(compact["also_listed_on"]), 1)

        # Opting into duplicates shows both listings
        res_all = search_cars(self.conn, SearchFilters(models=["Creta"], include_duplicates=True))
        self.assertEqual(res_all["total_matches"], 2)

    def test_global_facets_cache_hit_and_grouping_sets(self) -> None:
        import backend.search_engine as se

        se._GLOBAL_FACETS_CACHE.clear()
        orig_execute = self.conn.execute
        facet_queries: list[str] = []

        def tracked_execute(sql: str, params: Any = None):
            if "GROUP BY" in sql:
                facet_queries.append(sql)
            return orig_execute(sql, params)

        with patch.object(self.conn, "execute", side_effect=tracked_execute):
            r1 = search_cars(self.conn, SearchFilters(limit=5))
            first_count = len(facet_queries)
            r2 = search_cars(self.conn, SearchFilters(limit=5))
            second_count = len(facet_queries)

        self.assertEqual(first_count, 1)  # Consolidated into a single GROUPING SETS query
        self.assertEqual(second_count, 1)  # Second call hit _GLOBAL_FACETS_CACHE with 0 GROUP BY queries
        self.assertEqual(r1["facets"], r2["facets"])

    def test_connect_postgres_rejects_invalid_schema(self) -> None:
        with self.assertRaises(ValueError):
            connect_postgres(self.db_url, schema="bad; DROP TABLE listings")

    def test_stream_chat_releases_pool_conn_during_llm_wait(self) -> None:
        checked_out = 0
        max_checked_out_during_llm = -1

        class TrackedConn:
            def __init__(self, inner: DbConnection) -> None:
                self._inner = inner

            def __getattr__(self, name: str) -> Any:
                return getattr(self._inner, name)

            def close(self) -> None:
                nonlocal checked_out
                checked_out -= 1

        def conn_factory() -> Any:
            nonlocal checked_out
            checked_out += 1
            return TrackedConn(self.conn)

        class CheckingGateway:
            def _use_anthropic(self, _k: str | None = None) -> bool:
                return True

            async def chat_completion(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
                nonlocal max_checked_out_during_llm
                max_checked_out_during_llm = max(max_checked_out_during_llm, checked_out)
                return {"choices": [{"message": {"content": "Ready to help!", "tool_calls": []}}]}

        async def _run() -> list[str]:
            out = []
            async for chunk in stream_chat(
                conn_factory=conn_factory,
                gateway=CheckingGateway(),  # type: ignore[arg-type]
                session_id="pool-release-test",
                user_message="show petrol suvs",
            ):
                out.append(chunk)
            return out

        chunks = asyncio.run(_run())
        self.assertTrue(any("Ready to help!" in c for c in chunks))
        self.assertEqual(max_checked_out_during_llm, 0)
        self.assertEqual(checked_out, 0)

    def test_list_chat_history_multi_turn_parity(self) -> None:
        from backend.state_store import list_chat_history, record_history_entry, save_session_state

        save_session_state(self.conn, "hist-1", {"cities": ["delhi"]})
        record_history_entry(
            self.conn, session_id="hist-1", title="Delhi SUVs", turn_id="t1", role="user", content="SUVs in Delhi"
        )
        record_history_entry(
            self.conn, session_id="hist-1", title="Delhi SUVs", turn_id="t2", role="assistant", content="Found 5 SUVs"
        )
        items = list_chat_history(self.conn, limit=10)
        match = next((x for x in items if x["session_id"] == "hist-1"), None)
        self.assertIsNotNone(match)
        assert match is not None
        self.assertEqual(match["title"], "Delhi SUVs")
        self.assertEqual(match["turn_count"], 2)
        self.assertEqual(match["preview"], "Found 5 SUVs")
        self.assertEqual(match["filters"], {"cities": ["delhi"]})

    def test_multi_turn_tool_provenance_preserved_in_history(self) -> None:
        self.assertIn("MULTI-TURN VERIFICATION", SYSTEM_PROMPT)

        class _MultiTurnStub:
            def __init__(self) -> None:
                self.captured: list[list[dict[str, Any]]] = []
                self._turn = 0

            def _use_anthropic(self, _api_key=None) -> bool:
                return True

            async def chat_completion(self, messages, **_kwargs):
                self.captured.append(messages)
                self._turn += 1
                if self._turn == 1:
                    return {
                        "choices": [
                            {
                                "message": {
                                    "content": "",
                                    "tool_calls": [
                                        {
                                            "id": "toolu_mt1",
                                            "type": "function",
                                            "function": {
                                                "name": "search_inventory",
                                                "arguments": {"filter_patch": {"fuels": ["diesel"]}},
                                            },
                                        }
                                    ],
                                }
                            }
                        ],
                        "anthropic_content": [
                            {
                                "type": "tool_use",
                                "id": "toolu_mt1",
                                "name": "search_inventory",
                                "input": {"filter_patch": {"fuels": ["diesel"]}},
                            }
                        ],
                    }
                if self._turn == 2:
                    return {"choices": [{"message": {"content": "Found 2021 Hyundai i20 Asta 1.5 CRDi at ₹9.25 L.", "tool_calls": []}}]}
                return {"choices": [{"message": {"content": "Verified from live inventory.", "tool_calls": []}}]}

        stub = _MultiTurnStub()

        async def _turn(sid: str | None, msg: str) -> str:
            events = [
                ev
                async for ev in stream_chat(
                    conn=self.conn,
                    gateway=stub,  # type: ignore[arg-type]
                    session_id=sid,
                    user_message=msg,
                )
            ]
            sess_ev = next(line for line in events if "event: session" in line)
            return json.loads(sess_ev.split("data:", 1)[1].strip())["session_id"]

        sid = asyncio.run(_turn(None, "show diesel hatchbacks"))
        asyncio.run(_turn(sid, "So, they're just made up?"))

        # Turn 2 gateway call must include verified tool provenance on the prior assistant message
        turn2_msgs = stub.captured[2]
        prior_assistant_msgs = [m for m in turn2_msgs if m["role"] == "assistant"]
        self.assertEqual(len(prior_assistant_msgs), 1)
        prior_text = prior_assistant_msgs[0]["content"]
        self.assertIn("[VERIFIED TOOL PROVENANCE", prior_text)
        self.assertIn('"tool": "search_inventory"', prior_text)
        self.assertIn("2021 Hyundai i20 Asta 1.5 CRDi", prior_text)

        # Legacy meta={"refs": [...]} rows without tools_used/grounded_cars still annotate prior_verified_refs
        legacy = _format_history([
            {"role": "user", "content": "hi", "meta": {}},
            {"role": "assistant", "content": "| 1 | Hummer EV |", "meta": {"refs": ["bigboytoyz:3020"]}},
        ])
        self.assertIn('"prior_verified_refs": ["bigboytoyz:3020"]', legacy[1]["content"])

    def test_price_sort_zero_last_merge_bounds_emi_guard_and_summary(self) -> None:
        # 1. merge_filters clears stale conflicting min_price_inr when narrowing max_price_inr
        narrowed = merge_filters(SearchFilters(min_price_inr=100000, makes=["Hyundai"]), {"max_price_inr": 99999})
        self.assertIsNone(narrowed.min_price_inr)
        self.assertEqual(narrowed.max_price_inr, 99999)
        self.assertEqual(narrowed.makes, ["Hyundai"])

        # 2. Model normalization unifies GMC Hummer EV variants
        self.assertEqual(normalize_model("GMC", "Hummer", "GMC HUMMER EV 3X SUV EDITION 1"), "Hummer EV SUV")
        self.assertEqual(normalize_model("GMC", "Hummer EV SUV", "GMC Hummer EV SUV 3X 4WD"), "Hummer EV SUV")

        # 3. Bogus tiny CarWale EMI (emi_inr=7 on ₹4.10 Cr) is corrected, price_inr=0 sorts last on price_asc,
        #    and summarize_matches reports accurate min/max/sources across unshown results
        self.conn.executemany(
            """
            INSERT INTO listings (
                source, listing_id, segment, url, title, make, model, make_month_year,
                year, kms, fuel_type, transmission, body_type, ownership, owner_number,
                color, rto, registration_number, registration_type, insurance_type,
                insurance_validity, price_inr, price_raw, market_price_inr, savings_inr,
                emi_inr, status, is_certified, location, brand_id, shortlisted_count,
                dealer_last_updated, description, warranty, modifications, video_url,
                contact_phone, whatsapp_url, image_url, gallery_images_json, benefits_json,
                features_json, specs_json, raw_card_json, is_active, etl_state, card_hash,
                full_hash, first_seen_at, last_seen_at, updated_at, removed_at,
                details_fetched_at, last_run_id
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            [
                (
                    "carwale", "cw_hummer_bad_emi", "all", "https://carwale.example/h1",
                    "GMC Hummer EV SUV 3X 4WD", "GMC", "Hummer EV SUV", "2026", 2026, 101,
                    "Electric", "Automatic", "SUV", "1st Owner", 1, "White", None, None,
                    None, None, None, 41000000, "₹4.10 Cr", None, None, 7, "Available", 0,
                    "Mumbai", None, None, None, "Hummer EV", None, None, None, None, None,
                    None, '[]', '[]', '{}', '{}', '{}', 1, "active", "h_hw", "f_hw",
                    "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1,
                ),
                (
                    "bigboytoyz", "bbt_0_price", "all", "https://bbt.example/z0",
                    "BMW Z4 M40i LCI", "BMW", "Z4", "2025", 2025, 100,
                    "Petrol", "Automatic", "Convertible", "1st Owner", 1, "Red", None, None,
                    None, None, None, 0, "Price on Request", None, None, None, "Available", 0,
                    "Delhi", None, None, None, "Unpriced Z4", None, None, None, None, None,
                    None, '[]', '[]', '{}', '{}', '{}', 1, "active", "h_z0", "f_z0",
                    "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1,
                ),
            ],
        )
        self.conn.commit()
        rebuild_search_index(self.conn)

        hummer_details = get_car_details(self.conn, ["carwale:cw_hummer_bad_emi"])[0]
        self.assertGreater(hummer_details["emi_est_inr"], 500000)

        cheapest = search_cars(self.conn, SearchFilters(sort_by="price_asc"))
        self.assertGreater(cheapest["items"][0]["price_inr"], 0)
        self.assertEqual(cheapest["items"][-1]["ref"], "bigboytoyz:bbt_0_price")

        summary = summarize_matches(self.conn, SearchFilters())
        self.assertGreater(summary["min_price_inr"], 0)
        self.assertEqual(summary["max_price_inr"], 41000000)
        self.assertTrue(any(s["source"] == "carwale" for s in summary["sources"]))

        # 4. Known 7-seater models & 7 STR specs are discoverable via text_query="7 seater",
        #    and SYSTEM_PROMPT forbids locking a min_price_inr from prior results
        self.conn.execute(
            """
            INSERT INTO listings (
                source, listing_id, segment, url, title, make, model, make_month_year,
                year, kms, fuel_type, transmission, body_type, ownership, owner_number,
                color, rto, registration_number, registration_type, insurance_type,
                insurance_validity, price_inr, price_raw, market_price_inr, savings_inr,
                emi_inr, status, is_certified, location, brand_id, shortlisted_count,
                dealer_last_updated, description, warranty, modifications, video_url,
                contact_phone, whatsapp_url, image_url, gallery_images_json, benefits_json,
                features_json, specs_json, raw_card_json, is_active, etl_state, card_hash,
                full_hash, first_seen_at, last_seen_at, updated_at, removed_at,
                details_fetched_at, last_run_id
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "carwale", "cw_fort7", "all", "https://carwale.example/f7",
                "Toyota Fortuner Legender 4x4 AT", "Toyota", "Fortuner Legender", "2024", 2024, 15000,
                "Diesel", "Automatic", "SUV", "1st Owner", 1, "White", None, None,
                None, None, None, 4800000, "₹48.00 L", None, None, None, "Available", 0,
                "Delhi", None, None, None, "Legender", None, None, None, None, None,
                None, '[]', '[]', '{}', json.dumps({"Seats": "7"}), '{}', 1, "active", "h_f7", "f_f7",
                "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1,
            ),
        )
        self.conn.commit()
        rebuild_search_index(self.conn)
        sev = search_cars(self.conn, SearchFilters(body_types=["suv"], text_query="7 seater", sort_by="price_desc"))
        self.assertTrue(any(x["ref"] == "carwale:cw_fort7" for x in sev["items"]))
        self.assertIn("Never lock an artificial", SYSTEM_PROMPT)

    def test_diversity_display_formatting_and_no_cross_model_dedup(self) -> None:
        # 1. Pre-formatted Indian currency display prevents 7-digit EMI digit drops
        compact = _compact_car(
            {
                "ref": "carwale:c1",
                "source": "carwale",
                "title": "Rolls-Royce Cullinan SUV",
                "dealer_type": "aggregator",
                "price_inr": 111111111,
                "emi_est_inr": 1877711,
            },
            0,
        )
        self.assertEqual(compact["price_display"], "₹11.11 Cr")
        self.assertEqual(compact["emi_display"], "₹18,77,711/mo")

        # 2. BMW 530D mislabeled Petrol normalizes to diesel
        fl_norm, _, _ = normalize_fuel("Petrol", title="BMW 530D M SPORT")
        self.assertEqual(fl_norm, "diesel")

        # 3. diversify_candidates removes multi-city virtual clones first and spreads models
        raw = [
            {"ref": "c1", "make": "GMC", "model": "Yukon", "year": 2026, "kms": 101, "price_inr": 42500000},
            {"ref": "c2", "make": "GMC", "model": "Yukon", "year": 2026, "kms": 101, "price_inr": 42500000},
            {"ref": "c3", "make": "GMC", "model": "Yukon", "year": 2025, "kms": 5000, "price_inr": 39000000},
            {"ref": "c4", "make": "BMW", "model": "7 Series", "year": 2025, "kms": 4000, "price_inr": 15000000},
            {"ref": "c5", "make": "Porsche", "model": "911", "year": 2024, "kms": 2000, "price_inr": 25000000},
        ]
        div = diversify_candidates(raw, limit=5, per_model_cap=1)
        self.assertEqual([x["ref"] for x in div[:3]], ["c1", "c4", "c5"])
        div_sorted = diversify_candidates(
            [
                {"ref": "s1", "make": "Hyundai", "model": "Santro", "year": 2011, "kms": 30000, "price_inr": 38000},
                {"ref": "s2", "make": "Hyundai", "model": "Santro", "year": 2008, "kms": 31000, "price_inr": 40000},
                {"ref": "i1", "make": "Hyundai", "model": "i10", "year": 2011, "kms": 80000, "price_inr": 41000},
                {"ref": "e1", "make": "Hyundai", "model": "Eon", "year": 2012, "kms": 55000, "price_inr": 55000},
            ],
            limit=4,
            per_model_cap=1,
            sort_by="price_asc",
        )
        self.assertEqual([x["price_inr"] for x in div_sorted], [38000, 40000, 41000, 55000])

        # 4. Different models sharing a placeholder plate never cross-link in duplicate_refs_json
        self.conn.executemany(
            """
            INSERT INTO listings (
                source, listing_id, segment, url, title, make, model, make_month_year,
                year, kms, fuel_type, transmission, body_type, ownership, owner_number,
                color, rto, registration_number, registration_type, insurance_type,
                insurance_validity, price_inr, price_raw, market_price_inr, savings_inr,
                emi_inr, status, is_certified, location, brand_id, shortlisted_count,
                dealer_last_updated, description, warranty, modifications, video_url,
                contact_phone, whatsapp_url, image_url, gallery_images_json, benefits_json,
                features_json, specs_json, raw_card_json, is_active, etl_state, card_hash,
                full_hash, first_seen_at, last_seen_at, updated_at, removed_at,
                details_fetched_at, last_run_id
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            [
                (
                    "carwale", "mustang_fake", "all", "https://carwale.example/m1",
                    "Ford Mustang GT Fastback 5.0L V8", "Ford", "Mustang", "2020", 2020, 11000,
                    "Petrol", "Automatic", "Coupe", "1st Owner", 1, "Red", "MH01", "MH01AA1111",
                    None, None, None, 12000000, "₹1.20 Cr", None, None, None, "Available", 0,
                    "Mumbai", None, None, None, "Mustang", None, None, None, None, None,
                    None, '[]', '[]', '{}', '{}', '{}', 1, "active", "h_m1", "f_m1",
                    "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1,
                ),
                (
                    "carwale", "tundra_fake", "all", "https://carwale.example/t1",
                    "Toyota Tundra Pickup", "Toyota", "Tundra", "2021", 2021, 9000,
                    "Petrol", "Automatic", "SUV", "1st Owner", 1, "Black", "MH01", "MH01AA1111",
                    None, None, None, 14000000, "₹1.40 Cr", None, None, None, "Available", 0,
                    "Mumbai", None, None, None, "Tundra", None, None, None, None, None,
                    None, '[]', '[]', '{}', '{}', '{}', 1, "active", "h_t1", "f_t1",
                    "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1,
                ),
            ],
        )
        self.conn.commit()
        rebuild_search_index(self.conn)
        mustang = get_car_details(self.conn, ["carwale:mustang_fake"])[0]
        self.assertEqual(mustang["also_listed_on"], [])

    def test_metro_canonicalization_structured_filters_and_swift_isolation(self) -> None:
        self.conn.executemany(
            """
            INSERT INTO listings (
                source, listing_id, segment, url, title, make, model, make_month_year,
                year, kms, fuel_type, transmission, body_type, ownership, owner_number,
                color, rto, registration_number, registration_type, insurance_type,
                insurance_validity, price_inr, price_raw, market_price_inr, savings_inr,
                emi_inr, status, is_certified, location, brand_id, shortlisted_count,
                dealer_last_updated, description, warranty, modifications, video_url,
                contact_phone, whatsapp_url, image_url, gallery_images_json, benefits_json,
                features_json, specs_json, raw_card_json, is_active, etl_state, card_hash,
                full_hash, first_seen_at, last_seen_at, updated_at, removed_at,
                details_fetched_at, last_run_id
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            [
                (
                    "cars24", "m_ncr_swift", "all", "https://cars24.example/swift",
                    "2022 Maruti Suzuki Swift VXI CNG", "Maruti Suzuki", "Swift", "2022", 2022, 24000,
                    "CNG", "Manual", "Hatchback", "1st Owner", 1, "Midnight Black", "DL10", None,
                    None, None, None, 650000, "₹6.50 L", None, None, None, "Available", 1,
                    "Gurgaon", None, None, None, "Swift CNG", None, None, None, None, None,
                    None, '[]', '[]', '{}', '{}', '{}', 1, "active", "h_sw1", "f_sw1",
                    "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1,
                ),
                (
                    "cars24", "m_ncr_dzire", "all", "https://cars24.example/dzire",
                    "2022 Maruti Suzuki Swift Dzire VXI CNG", "Maruti Suzuki", "Swift Dzire", "2022", 2022, 28000,
                    "CNG", "Manual", "Sedan", "1st Owner", 1, "Pearl White", "DL10", None,
                    None, None, None, 720000, "₹7.20 L", None, None, None, "Available", 1,
                    "Noida", None, None, None, "Dzire CNG", None, None, None, None, None,
                    None, '[]', '[]', '{}', '{}', '{}', 1, "active", "h_dz1", "f_dz1",
                    "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1,
                ),
                (
                    "carwale", "cw_curvv_ev", "all", "https://carwale.example/curvv",
                    "2025 Tata Curvv.ev Empowered Plus A 55", "Tata", "Curvv", "2025", 2025, 4500,
                    "LPG", "Automatic", "SUV", "1st Owner", 1, "Daytona Grey", "Unregistered", "Unregistered",
                    "Unregistered", None, None, 1950000, "₹19.50 L", None, None, None, "Available", 0,
                    "Mumbai", None, None, None, "Unregistered Curvv EV", None, None, None, None, None,
                    None, '[]', '[]', '{}', '{}', '{}', 1, "active", "h_cv1", "f_cv1",
                    "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1,
                ),
                (
                    "cars24", "m_fortuner_7", "all", "https://cars24.example/fort",
                    "2021 Toyota Fortuner 2.8 4x2 AT", "Toyota", "Fortuner", "2021", 2021, 41000,
                    "Diesel", "Automatic", "SUV", "1st Owner", 1, "Black", "MH02", None,
                    None, None, None, 3200000, "₹32.00 L", None, None, None, "Available", 1,
                    "Thane", None, None, None, "7 seater Fortuner", None, None, None, None, None,
                    None, '[]', '[]', '{}', '{}', '{}', 1, "active", "h_ft1", "f_ft1",
                    "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1,
                ),
            ],
        )
        self.conn.commit()
        rebuild_search_index(self.conn)

        # H1: Metro aliases "Delhi NCR" and "Mumbai MMR" resolve cleanly
        ncr = search_cars(self.conn, SearchFilters(metros=["Delhi NCR"], fuels=["cng"]))
        self.assertEqual(ncr["total_matches"], 2)
        mmr = search_cars(self.conn, SearchFilters(metros=["Mumbai MMR"]))
        self.assertEqual(mmr["total_matches"], 2)

        # Swift must NOT match Swift Dzire
        swift_only = search_cars(self.conn, SearchFilters(models=["Swift"]))
        swift_ids = {c["listing_id"] for c in swift_only["items"]}
        self.assertIn("m_ncr_swift", swift_ids)
        self.assertNotIn("m_ncr_dzire", swift_ids)

        # M2: Curvv EV mislabeled as LPG is indexed as electric
        evs = search_cars(self.conn, SearchFilters(fuels=["electric"]))
        self.assertEqual([c["listing_id"] for c in evs["items"]], ["cw_curvv_ev"])

        # M4: Dark colour filter matches black + grey (and excludes Pearl White Dzire)
        dark = search_cars(self.conn, SearchFilters(colors=["dark"]))
        dark_ids = {c["listing_id"] for c in dark["items"]}
        self.assertTrue({"m_ncr_swift", "cw_curvv_ev", "m_fortuner_7"}.issubset(dark_ids))
        self.assertNotIn("m_ncr_dzire", dark_ids)

        # M8: Unregistered filter
        unreg = search_cars(self.conn, SearchFilters(unregistered_only=True))
        self.assertEqual([c["listing_id"] for c in unreg["items"]], ["cw_curvv_ev"])

        # M9: 7-seater filter
        seven = search_cars(self.conn, SearchFilters(seven_seater_only=True))
        self.assertEqual([c["listing_id"] for c in seven["items"]], ["m_fortuner_7"])

    def test_great_deal_outlier_exclusion_and_emi_bounds(self) -> None:
        self.conn.executemany(
            """
            INSERT INTO listings (
                source, listing_id, segment, url, title, make, model, make_month_year,
                year, kms, fuel_type, transmission, body_type, ownership, owner_number,
                color, rto, registration_number, registration_type, insurance_type,
                insurance_validity, price_inr, price_raw, market_price_inr, savings_inr,
                emi_inr, status, is_certified, location, brand_id, shortlisted_count,
                dealer_last_updated, description, warranty, modifications, video_url,
                contact_phone, whatsapp_url, image_url, gallery_images_json, benefits_json,
                features_json, specs_json, raw_card_json, is_active, etl_state, card_hash,
                full_hash, first_seen_at, last_seen_at, updated_at, removed_at,
                details_fetched_at, last_run_id
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            [
                (
                    "carwale", f"city_{i}", "all", f"https://carwale.example/c{i}",
                    "2020 Honda City VX", "Honda", "City", "2020", 2020, 40000 + i * 1000,
                    "Petrol", "Manual", "Sedan", "1st Owner", 1, "White", "MH01", None,
                    None, None, None, price, f"₹{price}", None, None,
                    27365 if i == 1 else None, "Available", 0,
                    "Mumbai", None, None, None, "Honda City", None, None, None, None, None,
                    None, '[]', '[]', '{}', '{}', '{}', 1, "active", f"hc_{i}", f"hf_{i}",
                    "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", None, "2026-01-01T00:00:00Z", 1,
                )
                for i, price in enumerate([900000, 920000, 750000, 27500], start=1)
            ],
        )
        self.conn.commit()
        rebuild_search_index(self.conn)

        # H2: ₹27,500 (-96.9%) must NOT get Great Deal badge
        typo = get_car_details(self.conn, ["carwale:city_4"])[0]
        self.assertIsNone(typo["deal_badge"])
        valid_deal = get_car_details(self.conn, ["carwale:city_3"])[0]
        self.assertEqual(valid_deal["deal_badge"], "Great Deal")

        # H3: Bogus ₹27,365/mo EMI on ₹9.2L City is replaced by ~₹15,541/mo standard quote
        city1 = get_car_details(self.conn, ["carwale:city_1"])[0]
        self.assertLess(city1["emi_est_inr"], 20000)

    def test_live_token_streaming_and_ambiguity_no_zero_total_cards(self) -> None:
        class StreamingGateway:
            def _use_anthropic(self, _k: str | None = None) -> bool:
                return True

            async def stream_anthropic_turn(self, *_args: Any, **_kwargs: Any):
                yield ("text", "Here ")
                yield ("text", "is ")
                yield ("text", "live.")
                yield (
                    "done",
                    {
                        "content": "Here is live.",
                        "anthropic_content": [{"type": "text", "text": "Here is live."}],
                        "tool_calls": [],
                        "stop_reason": "end_turn",
                    },
                )

        async def _run() -> list[str]:
            out = []
            async for chunk in stream_chat(
                conn=self.conn,
                gateway=StreamingGateway(),  # type: ignore[arg-type]
                session_id="live-stream-test",
                user_message="hello",
            ):
                out.append(chunk)
            return out

        events = asyncio.run(_run())
        deltas = [e for e in events if e.startswith("event: delta\n")]
        self.assertEqual(len(deltas), 3)

        # H4: Ambiguity 0-match query must NOT emit candidates while reporting total_matches == 0
        from backend.orchestrator import _execute_tool

        payload, sse_events, *_ = _execute_tool(
            self.conn,
            "search_inventory",
            {"reset_filters": True, "filter_patch": {"max_price_inr": 15000}},
            SearchFilters(),
            [],
            [],
        )
        self.assertEqual(payload["total_matches"], 0)
        self.assertFalse(any(e.startswith("event: candidates\n") for e in sse_events))
