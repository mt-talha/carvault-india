#!/usr/bin/env python3
"""Single-mode parallel ETL orchestrator with structured logging and SIGTERM resume.

Every run executes all crawler modules in parallel, checkpoints cards and detail
pages incrementally to PostgreSQL, handles SIGTERM/SIGINT gracefully so
already-checkpointed listings are skipped on restart, records per-module
diagnostics in `site_runs`, and exports active/report JSON snapshots.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from backend.db import DbConnection, _hybrid_row_factory, acquire_from_pool, connect_postgres, create_pg_pool
from crawlers import CRAWLER_REGISTRY, BaseDealerScraper
from crawlers.base import CarListing, normalize_registration_number

logger = logging.getLogger("etl")

DEFAULT_DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://carvault:carvault@127.0.0.1:5432/carvault"
).strip()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS etl_runs (
    run_id BIGSERIAL PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    sites_json TEXT NOT NULL,
    inserted_count INTEGER NOT NULL DEFAULT 0,
    updated_count INTEGER NOT NULL DEFAULT 0,
    removed_count INTEGER NOT NULL DEFAULT 0,
    reactivated_count INTEGER NOT NULL DEFAULT 0,
    unchanged_count INTEGER NOT NULL DEFAULT 0,
    details_fetched_count INTEGER NOT NULL DEFAULT 0,
    failed_sites_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS site_runs (
    id BIGSERIAL PRIMARY KEY,
    run_id INTEGER NOT NULL,
    site TEXT NOT NULL,
    module_name TEXT NOT NULL,
    dealer_name TEXT NOT NULL,
    city_region TEXT NOT NULL,
    status TEXT NOT NULL,
    phase TEXT NOT NULL,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    extracted_count INTEGER NOT NULL DEFAULT 0,
    inserted_count INTEGER NOT NULL DEFAULT 0,
    updated_count INTEGER NOT NULL DEFAULT 0,
    removed_count INTEGER NOT NULL DEFAULT 0,
    reactivated_count INTEGER NOT NULL DEFAULT 0,
    unchanged_count INTEGER NOT NULL DEFAULT 0,
    details_fetched_count INTEGER NOT NULL DEFAULT 0,
    detail_errors_count INTEGER NOT NULL DEFAULT 0,
    error_type TEXT,
    error_message TEXT,
    traceback TEXT
);

CREATE INDEX IF NOT EXISTS idx_site_runs_run ON site_runs (run_id, site);

CREATE TABLE IF NOT EXISTS listings (
    source TEXT NOT NULL,
    listing_id TEXT NOT NULL,
    segment TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    make TEXT,
    model TEXT,
    make_month_year TEXT,
    year INTEGER,
    kms INTEGER,
    fuel_type TEXT,
    transmission TEXT,
    body_type TEXT,
    ownership TEXT,
    owner_number INTEGER,
    color TEXT,
    rto TEXT,
    registration_number TEXT,
    canonical_reg_no TEXT,
    registration_type TEXT,
    insurance_type TEXT,
    insurance_validity TEXT,
    price_inr BIGINT,
    price_raw TEXT,
    market_price_inr BIGINT,
    savings_inr BIGINT,
    emi_inr BIGINT,
    status TEXT NOT NULL,
    is_certified INTEGER NOT NULL DEFAULT 0,
    location TEXT,
    brand_id TEXT,
    shortlisted_count INTEGER,
    dealer_last_updated TEXT,
    description TEXT,
    warranty TEXT,
    modifications TEXT,
    video_url TEXT,
    contact_phone TEXT,
    whatsapp_url TEXT,
    image_url TEXT,
    gallery_images_json TEXT NOT NULL DEFAULT '[]',
    benefits_json TEXT NOT NULL DEFAULT '[]',
    features_json TEXT NOT NULL DEFAULT '{}',
    specs_json TEXT NOT NULL DEFAULT '{}',
    raw_card_json TEXT NOT NULL DEFAULT '{}',
    is_active INTEGER NOT NULL DEFAULT 1,
    etl_state TEXT NOT NULL DEFAULT 'active',
    card_hash TEXT NOT NULL,
    full_hash TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    removed_at TEXT,
    details_fetched_at TEXT,
    last_run_id INTEGER NOT NULL,
    PRIMARY KEY (source, listing_id)
);

CREATE INDEX IF NOT EXISTS idx_listings_active ON listings (is_active, source);
CREATE INDEX IF NOT EXISTS idx_listings_price ON listings (is_active, price_inr);
CREATE INDEX IF NOT EXISTS idx_listings_make_year ON listings (is_active, make, year);
CREATE INDEX IF NOT EXISTS idx_listings_first_seen ON listings (first_seen_at DESC, last_seen_at DESC) WHERE is_active = 1;
ALTER TABLE listings ADD COLUMN IF NOT EXISTS canonical_reg_no TEXT;
CREATE INDEX IF NOT EXISTS idx_listings_canonical_reg ON listings (is_active, canonical_reg_no) WHERE canonical_reg_no IS NOT NULL;

CREATE TABLE IF NOT EXISTS price_history (
    id BIGSERIAL PRIMARY KEY,
    source TEXT NOT NULL,
    listing_id TEXT NOT NULL,
    price_inr BIGINT,
    price_raw TEXT,
    recorded_at TEXT NOT NULL,
    run_id INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_price_history_item ON price_history (source, listing_id, recorded_at);

CREATE TABLE IF NOT EXISTS etl_changelog (
    id BIGSERIAL PRIMARY KEY,
    run_id INTEGER NOT NULL,
    source TEXT NOT NULL,
    listing_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    changed_fields_json TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_changelog_run ON etl_changelog (run_id, source);
"""

TRACKED_DIFF_FIELDS = (
    "segment",
    "url",
    "title",
    "make",
    "model",
    "make_month_year",
    "year",
    "kms",
    "fuel_type",
    "transmission",
    "body_type",
    "ownership",
    "owner_number",
    "color",
    "rto",
    "registration_number",
    "registration_type",
    "insurance_type",
    "insurance_validity",
    "price_inr",
    "price_raw",
    "market_price_inr",
    "savings_inr",
    "emi_inr",
    "status",
    "is_certified",
    "location",
    "shortlisted_count",
    "dealer_last_updated",
    "description",
    "warranty",
    "modifications",
    "video_url",
    "image_url",
    "gallery_images",
    "benefits",
    "features",
    "specs",
)


def configure_logging(log_file: Path | None = Path("data/logs/etl.log"), level: int = logging.INFO) -> None:
    """Configure root console + rotating file logging cleanly without duplicate handlers."""
    root = logging.getLogger()
    root.setLevel(level)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")

    # Replace existing stream/file handlers configured by us
    for h in list(root.handlers):
        if getattr(h, "_etl_managed", False):
            root.removeHandler(h)
            h.close()

    stream_h = logging.StreamHandler(sys.stdout)
    stream_h.setFormatter(fmt)
    setattr(stream_h, "_etl_managed", True)
    root.addHandler(stream_h)

    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_h = RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
        file_h.setFormatter(fmt)
        setattr(file_h, "_etl_managed", True)
        root.addHandler(file_h)

    # Silence noisy httpx per-request INFO logs
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def init_db(db_url: str | None = None, *, schema: str | None = None) -> DbConnection:
    """Connect to PostgreSQL and ensure ETL schema exists."""
    conn = connect_postgres(db_url or DEFAULT_DATABASE_URL, schema=schema)
    conn.executescript(SCHEMA_SQL)
    return conn


def row_to_dict(row: Any) -> dict[str, Any]:
    """Convert a listings row into a clean JSON-serializable dict."""
    return {
        "source": row["source"],
        "segment": row["segment"],
        "listing_id": row["listing_id"],
        "url": row["url"],
        "title": row["title"],
        "make": row["make"],
        "model": row["model"],
        "make_month_year": row["make_month_year"],
        "year": row["year"],
        "kms": row["kms"],
        "fuel_type": row["fuel_type"],
        "transmission": row["transmission"],
        "body_type": row["body_type"],
        "ownership": row["ownership"],
        "owner_number": row["owner_number"],
        "color": row["color"],
        "rto": row["rto"],
        "registration_number": row["registration_number"],
        "canonical_reg_no": row["canonical_reg_no"] if "canonical_reg_no" in row.keys() else normalize_registration_number(row["registration_number"]),
        "registration_type": row["registration_type"],
        "insurance_type": row["insurance_type"],
        "insurance_validity": row["insurance_validity"],
        "price_inr": row["price_inr"],
        "price_raw": row["price_raw"],
        "market_price_inr": row["market_price_inr"],
        "savings_inr": row["savings_inr"],
        "emi_inr": row["emi_inr"],
        "status": row["status"],
        "is_certified": bool(row["is_certified"]),
        "location": row["location"],
        "brand_id": row["brand_id"],
        "shortlisted_count": row["shortlisted_count"],
        "dealer_last_updated": row["dealer_last_updated"],
        "description": row["description"],
        "warranty": row["warranty"],
        "modifications": row["modifications"],
        "video_url": row["video_url"],
        "contact_phone": row["contact_phone"],
        "whatsapp_url": row["whatsapp_url"],
        "image_url": row["image_url"],
        "gallery_images": json.loads(row["gallery_images_json"]),
        "benefits": json.loads(row["benefits_json"]),
        "features": json.loads(row["features_json"]),
        "specs": json.loads(row["specs_json"]),
        "raw_card": json.loads(row["raw_card_json"]),
        "etl": {
            "is_active": bool(row["is_active"]),
            "state": row["etl_state"],
            "first_seen_at": row["first_seen_at"],
            "last_seen_at": row["last_seen_at"],
            "updated_at": row["updated_at"],
            "removed_at": row["removed_at"],
            "details_fetched_at": row["details_fetched_at"],
        },
    }


def _preserve_existing_details(listing: CarListing, prev: Any) -> None:
    """Retain stored detail attributes when detail fetch is skipped or failed."""
    listing.make = listing.make or prev["make"]
    listing.model = listing.model or prev["model"]
    listing.make_month_year = listing.make_month_year or prev["make_month_year"]
    listing.year = listing.year if listing.year is not None else prev["year"]
    listing.kms = listing.kms if listing.kms is not None else prev["kms"]
    listing.fuel_type = listing.fuel_type or prev["fuel_type"]
    listing.transmission = listing.transmission or prev["transmission"]
    listing.body_type = listing.body_type or prev["body_type"]
    listing.ownership = listing.ownership or prev["ownership"]
    listing.owner_number = listing.owner_number if listing.owner_number is not None else prev["owner_number"]
    listing.color = listing.color or prev["color"]
    listing.rto = listing.rto or prev["rto"]
    listing.registration_number = listing.registration_number or prev["registration_number"]
    listing.registration_type = listing.registration_type or prev["registration_type"]
    listing.insurance_type = listing.insurance_type or prev["insurance_type"]
    listing.insurance_validity = listing.insurance_validity or prev["insurance_validity"]
    listing.price_inr = listing.price_inr if listing.price_inr is not None else prev["price_inr"]
    listing.market_price_inr = listing.market_price_inr if listing.market_price_inr is not None else prev["market_price_inr"]
    listing.savings_inr = listing.savings_inr if listing.savings_inr is not None else prev["savings_inr"]
    listing.emi_inr = listing.emi_inr if listing.emi_inr is not None else prev["emi_inr"]
    listing.is_certified = listing.is_certified or bool(prev["is_certified"])
    listing.location = listing.location or prev["location"]
    listing.shortlisted_count = listing.shortlisted_count if listing.shortlisted_count is not None else prev["shortlisted_count"]
    listing.dealer_last_updated = listing.dealer_last_updated or prev["dealer_last_updated"]
    listing.description = listing.description or prev["description"]
    listing.warranty = listing.warranty or prev["warranty"]
    listing.modifications = listing.modifications or prev["modifications"]
    listing.video_url = listing.video_url or prev["video_url"]
    listing.contact_phone = listing.contact_phone or prev["contact_phone"]
    listing.whatsapp_url = listing.whatsapp_url or prev["whatsapp_url"]
    listing.gallery_images = listing.gallery_images or json.loads(prev["gallery_images_json"])
    listing.benefits = listing.benefits or json.loads(prev["benefits_json"])
    listing.features = listing.features or json.loads(prev["features_json"])
    listing.specs = listing.specs or json.loads(prev["specs_json"])


def _compute_field_diff(prev: Any, listing: CarListing) -> dict[str, dict[str, Any]]:
    """Compute field-level {old, new} diffs for updated records."""
    old_dict = row_to_dict(prev)
    new_dict = asdict(listing)
    diffs: dict[str, dict[str, Any]] = {}
    for field_name in TRACKED_DIFF_FIELDS:
        old_val = old_dict.get(field_name)
        new_val = new_dict.get(field_name)
        if old_val != new_val:
            diffs[field_name] = {"old": old_val, "new": new_val}
    return diffs


_UPSERT_LISTING_SQL = """
INSERT INTO listings (
    source, listing_id, segment, url, title, make, model, make_month_year,
    year, kms, fuel_type, transmission, body_type, ownership, owner_number,
    color, rto, registration_number, canonical_reg_no, registration_type, insurance_type,
    insurance_validity, price_inr, price_raw, market_price_inr, savings_inr,
    emi_inr, status, is_certified, location, brand_id, shortlisted_count,
    dealer_last_updated, description, warranty, modifications, video_url,
    contact_phone, whatsapp_url, image_url, gallery_images_json,
    benefits_json, features_json, specs_json, raw_card_json,
    is_active, etl_state, card_hash, full_hash,
    first_seen_at, last_seen_at, updated_at, removed_at,
    details_fetched_at, last_run_id
) VALUES (
    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1,
    'active', ?, ?, ?, ?, ?, NULL, ?, ?
)
ON CONFLICT(source, listing_id) DO UPDATE SET
    segment = excluded.segment,
    url = excluded.url,
    title = excluded.title,
    make = excluded.make,
    model = excluded.model,
    make_month_year = excluded.make_month_year,
    year = excluded.year,
    kms = excluded.kms,
    fuel_type = excluded.fuel_type,
    transmission = excluded.transmission,
    body_type = excluded.body_type,
    ownership = excluded.ownership,
    owner_number = excluded.owner_number,
    color = excluded.color,
    rto = excluded.rto,
    registration_number = excluded.registration_number,
    canonical_reg_no = excluded.canonical_reg_no,
    registration_type = excluded.registration_type,
    insurance_type = excluded.insurance_type,
    insurance_validity = excluded.insurance_validity,
    price_inr = excluded.price_inr,
    price_raw = excluded.price_raw,
    market_price_inr = excluded.market_price_inr,
    savings_inr = excluded.savings_inr,
    emi_inr = excluded.emi_inr,
    status = excluded.status,
    is_certified = excluded.is_certified,
    location = excluded.location,
    brand_id = excluded.brand_id,
    shortlisted_count = excluded.shortlisted_count,
    dealer_last_updated = excluded.dealer_last_updated,
    description = excluded.description,
    warranty = excluded.warranty,
    modifications = excluded.modifications,
    video_url = excluded.video_url,
    contact_phone = excluded.contact_phone,
    whatsapp_url = excluded.whatsapp_url,
    image_url = excluded.image_url,
    gallery_images_json = excluded.gallery_images_json,
    benefits_json = excluded.benefits_json,
    features_json = excluded.features_json,
    specs_json = excluded.specs_json,
    raw_card_json = excluded.raw_card_json,
    is_active = 1,
    etl_state = 'active',
    card_hash = excluded.card_hash,
    full_hash = excluded.full_hash,
    last_seen_at = excluded.last_seen_at,
    updated_at = excluded.updated_at,
    removed_at = NULL,
    details_fetched_at = excluded.details_fetched_at,
    last_run_id = excluded.last_run_id
"""


def _listing_upsert_params(
    listing: CarListing,
    card_hash: str,
    full_hash: str,
    first_seen_at: str,
    now_iso: str,
    details_fetched_at: str | None,
    run_id: int,
) -> tuple[Any, ...]:
    canonical_reg = normalize_registration_number(listing.registration_number)
    return (
        listing.source,
        listing.listing_id,
        listing.segment,
        listing.url,
        listing.title,
        listing.make,
        listing.model,
        listing.make_month_year,
        listing.year,
        listing.kms,
        listing.fuel_type,
        listing.transmission,
        listing.body_type,
        listing.ownership,
        listing.owner_number,
        listing.color,
        listing.rto,
        listing.registration_number,
        canonical_reg,
        listing.registration_type,
        listing.insurance_type,
        listing.insurance_validity,
        listing.price_inr,
        listing.price_raw,
        listing.market_price_inr,
        listing.savings_inr,
        listing.emi_inr,
        listing.status,
        int(listing.is_certified),
        listing.location,
        listing.brand_id,
        listing.shortlisted_count,
        listing.dealer_last_updated,
        listing.description,
        listing.warranty,
        listing.modifications,
        listing.video_url,
        listing.contact_phone,
        listing.whatsapp_url,
        listing.image_url,
        json.dumps(listing.gallery_images, ensure_ascii=False),
        json.dumps(listing.benefits, ensure_ascii=False),
        json.dumps(listing.features, ensure_ascii=False),
        json.dumps(listing.specs, ensure_ascii=False),
        json.dumps(listing.raw_card, ensure_ascii=False),
        card_hash,
        full_hash,
        first_seen_at,
        now_iso,
        now_iso,
        details_fetched_at,
        run_id,
    )


def _upsert_listing(
    conn: DbConnection,
    listing: CarListing,
    card_hash: str,
    full_hash: str,
    first_seen_at: str,
    now_iso: str,
    details_fetched_at: str | None,
    run_id: int,
) -> None:
    conn.execute(
        _UPSERT_LISTING_SQL,
        _listing_upsert_params(listing, card_hash, full_hash, first_seen_at, now_iso, details_fetched_at, run_id),
    )


def _reconcile_items_batch(
    conn: DbConnection,
    db_lock: threading.Lock,
    run_id: int,
    items: list[CarListing],
    card_hashes: dict[str, str],
    enriched_ids: set[str],
    site_counts: dict[str, int],
    changelog_events: list[dict[str, Any]],
    force_reenrich_ids: set[str] | None = None,
) -> None:
    """Persist a batch of extracted or newly enriched listings to PostgreSQL."""
    if not items:
        return
    deduped = list({(x.source, x.listing_id): x for x in items}.values())
    now_iso = utc_now_iso()
    by_source: dict[str, list[str]] = {}
    for item in deduped:
        by_source.setdefault(item.source, []).append(item.listing_id)

    with db_lock:
        with conn:
            prev_map: dict[tuple[str, str], Any] = {}
            for src, lids in by_source.items():
                for row in conn.execute(
                    "SELECT * FROM listings WHERE source = ? AND listing_id = ANY(?)",
                    (src, lids),
                ).fetchall():
                    prev_map[(row["source"], row["listing_id"])] = row

            upsert_rows: list[tuple[Any, ...]] = []
            price_history_rows: list[tuple[Any, ...]] = []
            changelog_rows: list[tuple[Any, ...]] = []
            unchanged_by_src: dict[str, list[str]] = {}

            for listing in deduped:
                card_hash = card_hashes[listing.listing_id]
                prev = prev_map.get((listing.source, listing.listing_id))

                is_enriched_now = listing.listing_id in enriched_ids
                if is_enriched_now:
                    details_fetched_at: str | None = now_iso
                elif force_reenrich_ids and listing.listing_id in force_reenrich_ids:
                    details_fetched_at = None
                    if prev is not None:
                        _preserve_existing_details(listing, prev)
                else:
                    details_fetched_at = prev["details_fetched_at"] if prev else None
                    if prev is not None:
                        _preserve_existing_details(listing, prev)

                full_hash = listing.full_signature()

                if prev is None:
                    upsert_rows.append(
                        _listing_upsert_params(
                            listing, card_hash, full_hash, now_iso, now_iso, details_fetched_at, run_id,
                        )
                    )
                    if listing.price_inr is not None:
                        price_history_rows.append(
                            (listing.source, listing.listing_id, listing.price_inr, listing.price_raw, now_iso, run_id)
                        )
                    changelog_rows.append(
                        (run_id, listing.source, listing.listing_id, "inserted", "{}", now_iso)
                    )
                    site_counts["inserted"] += 1
                    changelog_events.append(
                        {"source": listing.source, "listing_id": listing.listing_id, "event": "inserted", "title": listing.title}
                    )
                elif not prev["is_active"]:
                    diffs = _compute_field_diff(prev, listing)
                    upsert_rows.append(
                        _listing_upsert_params(
                            listing, card_hash, full_hash, prev["first_seen_at"], now_iso, details_fetched_at, run_id,
                        )
                    )
                    if listing.price_inr is not None and listing.price_inr != prev["price_inr"]:
                        price_history_rows.append(
                            (listing.source, listing.listing_id, listing.price_inr, listing.price_raw, now_iso, run_id)
                        )
                    changelog_rows.append(
                        (run_id, listing.source, listing.listing_id, "reactivated", json.dumps(diffs, ensure_ascii=False), now_iso)
                    )
                    site_counts["reactivated"] += 1
                    changelog_events.append(
                        {"source": listing.source, "listing_id": listing.listing_id, "event": "reactivated", "title": listing.title, "changes": diffs}
                    )
                elif prev["full_hash"] != full_hash or prev["card_hash"] != card_hash or is_enriched_now:
                    diffs = _compute_field_diff(prev, listing)
                    upsert_rows.append(
                        _listing_upsert_params(
                            listing, card_hash, full_hash, prev["first_seen_at"], now_iso, details_fetched_at, run_id,
                        )
                    )
                    if listing.price_inr != prev["price_inr"] and listing.price_inr is not None:
                        price_history_rows.append(
                            (listing.source, listing.listing_id, listing.price_inr, listing.price_raw, now_iso, run_id)
                        )
                    if diffs:
                        if prev["last_run_id"] == run_id and prev["details_fetched_at"] is None and is_enriched_now:
                            pass
                        else:
                            changelog_rows.append(
                                (run_id, listing.source, listing.listing_id, "updated", json.dumps(diffs, ensure_ascii=False), now_iso)
                            )
                            site_counts["updated"] += 1
                            changelog_events.append(
                                {"source": listing.source, "listing_id": listing.listing_id, "event": "updated", "title": listing.title, "changes": diffs}
                            )
                    else:
                        site_counts["unchanged"] += 1
                else:
                    unchanged_by_src.setdefault(listing.source, []).append(listing.listing_id)
                    site_counts["unchanged"] += 1

            if upsert_rows:
                conn.executemany(_UPSERT_LISTING_SQL, upsert_rows)
            for src, lids in unchanged_by_src.items():
                conn.execute(
                    "UPDATE listings SET last_seen_at = ?, last_run_id = ? WHERE source = ? AND listing_id = ANY(?)",
                    (now_iso, run_id, src, lids),
                )
            if price_history_rows:
                conn.executemany(
                    "INSERT INTO price_history (source, listing_id, price_inr, price_raw, recorded_at, run_id) VALUES (?, ?, ?, ?, ?, ?)",
                    price_history_rows,
                )
            if changelog_rows:
                conn.executemany(
                    "INSERT INTO etl_changelog (run_id, source, listing_id, event_type, changed_fields_json, recorded_at) VALUES (?, ?, ?, ?, ?, ?)",
                    changelog_rows,
                )


def _reconcile_removals(
    conn: DbConnection,
    db_lock: threading.Lock,
    run_id: int,
    site: str,
    seen_ids: set[str],
    hard_delete_removed: bool,
    site_counts: dict[str, int],
    changelog_events: list[dict[str, Any]],
) -> None:
    """Mark active listings missing from a completed site extract as removed."""
    now_iso = utc_now_iso()
    rem_diff_json = json.dumps({"etl_state": {"old": "active", "new": "removed"}})
    with db_lock:
        with conn:
            active_rows = conn.execute(
                "SELECT listing_id, title, price_inr FROM listings WHERE source = ? AND is_active = 1",
                (site,),
            ).fetchall()
            removed_ids: list[str] = []
            changelog_rows: list[tuple[Any, ...]] = []
            for row in active_rows:
                if row["listing_id"] not in seen_ids:
                    lid = row["listing_id"]
                    removed_ids.append(lid)
                    changelog_rows.append((run_id, site, lid, "removed", rem_diff_json, now_iso))
                    site_counts["removed"] += 1
                    changelog_events.append(
                        {
                            "source": site,
                            "listing_id": lid,
                            "event": "removed",
                            "title": row["title"],
                            "last_price_inr": row["price_inr"],
                        }
                    )
            if removed_ids:
                if hard_delete_removed:
                    conn.execute(
                        "DELETE FROM listings WHERE source = ? AND listing_id = ANY(?)",
                        (site, removed_ids),
                    )
                else:
                    conn.execute(
                        "UPDATE listings SET is_active = 0, etl_state = 'removed', removed_at = ?, updated_at = ?, last_run_id = ? WHERE source = ? AND listing_id = ANY(?)",
                        (now_iso, now_iso, run_id, site, removed_ids),
                    )
                conn.executemany(
                    "INSERT INTO etl_changelog (run_id, source, listing_id, event_type, changed_fields_json, recorded_at) VALUES (?, ?, ?, ?, ?, ?)",
                    changelog_rows,
                )


def _process_site(
    site: str,
    scraper: BaseDealerScraper,
    conn: DbConnection | None,
    db_lock: threading.Lock | None,
    run_id: int,
    existing_index: dict[str, tuple[str, int, str | None]],
    detail_limit: int | None,
    hard_delete_removed: bool,
    stop_event: threading.Event,
    checkpoint_batch_size: int = 10,
    etl_pool: Any = None,
) -> dict[str, Any]:
    """Run one dealer module: extract cards, checkpoint cards & removals, then enrich details in batches."""
    t0 = time.monotonic()
    module_name = type(scraper).__module__
    dealer_name = getattr(scraper, "dealer_name", site)
    city_region = getattr(scraper, "city_region", "")
    phase = "extract_listings"
    owns_conn = etl_pool is not None
    site_conn = acquire_from_pool(etl_pool) if etl_pool is not None else conn
    assert site_conn is not None
    site_db_lock = threading.Lock() if owns_conn else (db_lock or threading.Lock())

    site_counts = {
        "extracted": 0,
        "inserted": 0,
        "updated": 0,
        "removed": 0,
        "reactivated": 0,
        "unchanged": 0,
        "details_fetched": 0,
        "detail_errors": 0,
    }
    site_changelog: list[dict[str, Any]] = []

    try:
        logger.info("[%s] Extracting listing pages (%s)", site, city_region)
        extracted = scraper.iter_listing_pages()
        site_counts["extracted"] = len(extracted)
        if not extracted:
            raise RuntimeError(
                f"{module_name} returned 0 listings; aborting reconciliation to protect active state"
            )

        card_hashes: dict[str, str] = {}
        to_enrich: list[CarListing] = []
        unchanged_cards: list[CarListing] = []
        new_or_changed_cards: list[CarListing] = []
        seen_ids: set[str] = set()

        for item in extracted:
            seen_ids.add(item.listing_id)
            card_sig = item.card_signature()
            card_hashes[item.listing_id] = card_sig
            prev_meta = existing_index.get(item.listing_id)
            needs_detail = (
                prev_meta is None
                or not prev_meta[1]
                or prev_meta[2] is None
                or prev_meta[0] != card_sig
            )
            if needs_detail:
                to_enrich.append(item)
                new_or_changed_cards.append(item)
            else:
                unchanged_cards.append(item)

        if detail_limit is not None:
            to_enrich = to_enrich[:detail_limit]

        effective_batch_size = 50 if (checkpoint_batch_size == 10 and len(to_enrich) > 500) else checkpoint_batch_size

        # Stage 1 checkpoint: immediately persist cards & removals before detail fetching
        phase = "reconcile_cards"
        if scraper.requires_detail_fetch:
            # Persist unchanged cards & new/changed cards (if detail_limit caps enrichment, remaining cards still get saved)
            to_enrich_ids = {x.listing_id for x in to_enrich}
            initial_save = unchanged_cards + [x for x in new_or_changed_cards if x.listing_id not in to_enrich_ids]
            # Also save new cards right away with details_fetched_at=NULL so a SIGTERM mid-enrichment keeps them
            new_only = [x for x in to_enrich if existing_index.get(x.listing_id) is None]
            _reconcile_items_batch(
                site_conn, site_db_lock, run_id, initial_save + new_only,
                card_hashes, set(), site_counts, site_changelog,
            )
        else:
            # API-complete crawlers (e.g. Spinny) already have full detail data inline
            inline_enriched = {x.listing_id for x in to_enrich}
            _reconcile_items_batch(
                site_conn, site_db_lock, run_id, extracted,
                card_hashes, inline_enriched, site_counts, site_changelog,
            )
            site_counts["details_fetched"] = len(to_enrich)

        _reconcile_removals(
            site_conn, site_db_lock, run_id, site, seen_ids,
            hard_delete_removed, site_counts, site_changelog,
        )

        # Stage 2: Parallel detail enrichment with incremental batch checkpointing
        detail_errors: dict[str, str] = {}
        if scraper.requires_detail_fetch and to_enrich and not stop_event.is_set():
            phase = "enrich_details"
            logger.info("[%s] Enriching %d/%d listings in parallel (workers=%d)", site, len(to_enrich), len(extracted), scraper.detail_workers)
            pending_batch: list[CarListing] = []
            batch_lock = threading.Lock()
            completed_so_far = 0

            def _flush_locked() -> None:
                if not pending_batch:
                    return
                flushing = list(pending_batch)
                pending_batch.clear()
                _reconcile_items_batch(
                    site_conn, site_db_lock, run_id, flushing,
                    card_hashes, {x.listing_id for x in flushing},
                    site_counts, site_changelog,
                )

            completed_ids: set[str] = set()

            def _on_item_done(enriched_item: CarListing) -> None:
                nonlocal completed_so_far
                with batch_lock:
                    completed_ids.add(enriched_item.listing_id)
                    pending_batch.append(enriched_item)
                    completed_so_far += 1
                    if len(pending_batch) >= effective_batch_size:
                        _flush_locked()
                        logger.info("[%s] Detail checkpoint: %d/%d", site, completed_so_far, len(to_enrich))

            ok_cnt, detail_errors = scraper.enrich_many(to_enrich, on_item_done=_on_item_done)
            with batch_lock:
                _flush_locked()

            # Persist card-level updates (e.g. price/status changes) for any existing items whose detail fetch failed or was interrupted
            unfetched_changed = [
                x for x in to_enrich
                if x.listing_id not in completed_ids and existing_index.get(x.listing_id) is not None
            ]
            if unfetched_changed:
                _reconcile_items_batch(
                    site_conn, site_db_lock, run_id, unfetched_changed,
                    card_hashes, set(), site_counts, site_changelog,
                    force_reenrich_ids={x.listing_id for x in unfetched_changed},
                )

            site_counts["details_fetched"] = ok_cnt
            site_counts["detail_errors"] = len(detail_errors)
            if detail_errors:
                logger.warning("[%s] Completed with %d detail error(s): %s", site, len(detail_errors), list(detail_errors.items())[:3])

        duration_ms = round((time.monotonic() - t0) * 1000)
        if stop_event.is_set():
            site_status = "interrupted"
        elif detail_errors:
            site_status = "partial_error"
        else:
            site_status = "success"

        logger.info(
            "[%s] Finished (%s) in %dms: extracted=%d ins=%d upd=%d rem=%d unch=%d details=%d",
            site, site_status, duration_ms, site_counts["extracted"],
            site_counts["inserted"], site_counts["updated"], site_counts["removed"],
            site_counts["unchanged"], site_counts["details_fetched"],
        )

        with site_db_lock:
            with site_conn:
                site_conn.execute(
                    """
                    INSERT INTO site_runs (
                        run_id, site, module_name, dealer_name, city_region, status,
                        phase, duration_ms, extracted_count, inserted_count, updated_count,
                        removed_count, reactivated_count, unchanged_count,
                        details_fetched_count, detail_errors_count, error_message
                    ) VALUES (?, ?, ?, ?, ?, ?, 'complete', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id, site, module_name, dealer_name, city_region, site_status,
                        duration_ms, site_counts["extracted"], site_counts["inserted"],
                        site_counts["updated"], site_counts["removed"],
                        site_counts["reactivated"], site_counts["unchanged"],
                        site_counts["details_fetched"], site_counts["detail_errors"],
                        json.dumps(detail_errors, ensure_ascii=False) if detail_errors else None,
                    ),
                )

        return {
            "report": {
                "module": module_name,
                "dealer_name": dealer_name,
                "city_region": city_region,
                "status": site_status,
                "duration_ms": duration_ms,
                **site_counts,
                "detail_errors": detail_errors,
            },
            "changelog": site_changelog,
        }

    except InterruptedError:
        duration_ms = round((time.monotonic() - t0) * 1000)
        logger.warning("[%s] Interrupted during %s after %dms; partial progress preserved", site, phase, duration_ms)
        with site_db_lock:
            with site_conn:
                site_conn.execute(
                    """
                    INSERT INTO site_runs (
                        run_id, site, module_name, dealer_name, city_region, status,
                        phase, duration_ms, extracted_count, inserted_count, updated_count,
                        removed_count, reactivated_count, unchanged_count,
                        details_fetched_count, detail_errors_count, error_message
                    ) VALUES (?, ?, ?, ?, ?, 'interrupted', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Interrupted by signal')
                    """,
                    (
                        run_id, site, module_name, dealer_name, city_region, phase,
                        duration_ms, site_counts["extracted"], site_counts["inserted"],
                        site_counts["updated"], site_counts["removed"],
                        site_counts["reactivated"], site_counts["unchanged"],
                        site_counts["details_fetched"], site_counts["detail_errors"],
                    ),
                )
        return {
            "report": {
                "module": module_name,
                "dealer_name": dealer_name,
                "city_region": city_region,
                "status": "interrupted",
                "phase": phase,
                "duration_ms": duration_ms,
                **site_counts,
            },
            "changelog": site_changelog,
        }
    except Exception as exc:
        duration_ms = round((time.monotonic() - t0) * 1000)
        tb = traceback.format_exc()
        logger.error("[%s] FAILED at %s (%s: %s)", site, phase, type(exc).__name__, exc)
        with site_db_lock:
            with site_conn:
                site_conn.execute(
                    """
                    INSERT INTO site_runs (
                        run_id, site, module_name, dealer_name, city_region,
                        status, phase, duration_ms, error_type, error_message, traceback
                    ) VALUES (?, ?, ?, ?, ?, 'failed', ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id, site, module_name, dealer_name, city_region,
                        phase, duration_ms, type(exc).__name__, str(exc), tb,
                    ),
                )
        return {
            "report": {
                "module": module_name,
                "dealer_name": dealer_name,
                "city_region": city_region,
                "status": "failed",
                "phase": phase,
                "duration_ms": duration_ms,
                "error_type": type(exc).__name__,
                "error_message": str(exc),
                "traceback": tb,
            },
            "changelog": site_changelog,
        }
    finally:
        if owns_conn:
            site_conn.close()


def _export_active_snapshot(
    conn: DbConnection,
    out_json: Path,
    run_id: int,
    finished_at: str,
    run_status: str,
) -> None:
    """Stream active listings JSON snapshot via server-side PostgreSQL cursor."""
    count_rows = conn.execute(
        "SELECT source, COUNT(*) AS cnt FROM listings WHERE is_active = 1 GROUP BY source ORDER BY source"
    ).fetchall()
    active_counts = {r["source"]: int(r["cnt"]) for r in count_rows}
    total_active = sum(active_counts.values())
    conn.commit()

    out_json.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{out_json.name}.", dir=str(out_json.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            header_obj = {
                "run_id": run_id,
                "synced_at": finished_at,
                "status": run_status,
                "total_active_listings": total_active,
                "active_by_site": active_counts,
            }
            header_str = json.dumps(header_obj, ensure_ascii=False)
            fh.write(header_str[:-1] + ',"listings":[')
            first = True
            with conn._raw.transaction():
                with conn._raw.cursor(
                    name=f"export_active_{run_id}_{os.getpid()}",
                    row_factory=_hybrid_row_factory,
                ) as cur:
                    cur.itersize = 1000
                    cur.execute("SELECT * FROM listings WHERE is_active = 1 ORDER BY source, listing_id")
                    for row in cur:
                        if not first:
                            fh.write(",\n")
                        else:
                            first = False
                        fh.write(json.dumps(row_to_dict(row), ensure_ascii=False))
            fh.write("]}\n")
        os.replace(tmp_name, out_json)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def run_etl(
    db_url: str | None = None,
    *,
    db_schema: str | None = None,
    out_json: Path = Path("data/listings.json"),
    report_json: Path = Path("data/etl_report.json"),
    log_file: Path | None = Path("data/logs/etl.log"),
    sites: list[str] | None = None,
    site_workers: int = 8,
    detail_limit: int | None = None,
    delay_override: float | None = None,
    hard_delete_removed: bool = False,
    scrapers: dict[str, BaseDealerScraper] | None = None,
    stop_event: threading.Event | None = None,
    checkpoint_batch_size: int = 10,
    rebuild_index: bool = True,
) -> dict[str, Any]:
    """Execute the single unified parallel ETL sync across all requested dealer modules."""
    if log_file is not None or not logging.getLogger().handlers:
        configure_logging(log_file=log_file)

    resolved_db_url = db_url or DEFAULT_DATABASE_URL
    target_sites = sites or list(CRAWLER_REGISTRY.keys())
    conn = init_db(resolved_db_url, schema=db_schema)
    shutdown_event = stop_event or threading.Event()
    started_at = utc_now_iso()

    # Mark any dangling 'running' rows from an earlier SIGKILL as 'crashed'
    with conn:
        conn.execute(
            "UPDATE etl_runs SET status = 'crashed', finished_at = ? WHERE status = 'running'",
            (started_at,),
        )
        cur = conn.execute(
            "INSERT INTO etl_runs (started_at, status, sites_json) VALUES (?, 'running', ?) RETURNING run_id",
            (started_at, json.dumps(target_sites)),
        )
        run_id = int(cur.lastrowid)

    logger.info("Starting ETL run #%d across %d dealer module(s): %s", run_id, len(target_sites), ", ".join(target_sites))

    # Install graceful SIGTERM / SIGINT handlers when running on main thread
    prev_sigterm = None
    prev_sigint = None
    is_main_thread = threading.current_thread() is threading.main_thread()
    if is_main_thread:
        def _handle_signal(signum: int, _frame: Any) -> None:
            sig_name = signal.Signals(signum).name
            if not shutdown_event.is_set():
                logger.warning("Received %s — stopping new requests and flushing checkpoints...", sig_name)
                shutdown_event.set()

        prev_sigterm = signal.getsignal(signal.SIGTERM)
        prev_sigint = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGTERM, _handle_signal)
        signal.signal(signal.SIGINT, _handle_signal)

    existing_by_site: dict[str, dict[str, tuple[str, int, str | None]]] = {}
    for site in target_sites:
        rows = conn.execute(
            "SELECT listing_id, card_hash, is_active, details_fetched_at FROM listings WHERE source = ?",
            (site,),
        ).fetchall()
        existing_by_site[site] = {
            r["listing_id"]: (r["card_hash"], r["is_active"], r["details_fetched_at"])
            for r in rows
        }

    active_scrapers: dict[str, tuple[BaseDealerScraper, bool]] = {}
    for site in target_sites:
        if scrapers is not None and site in scrapers:
            sc = scrapers[site]
            sc.stop_event = shutdown_event
            active_scrapers[site] = (sc, False)
        else:
            sc = CRAWLER_REGISTRY[site](delay=delay_override)
            sc.stop_event = shutdown_event
            active_scrapers[site] = (sc, True)

    site_outputs: dict[str, dict[str, Any]] = {}
    max_workers = max(1, min(site_workers, len(target_sites)))
    etl_pool = create_pg_pool(
        resolved_db_url,
        min_size=1,
        max_size=max(2, max_workers + 1),
        schema=db_schema,
    )
    try:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {
                pool.submit(
                    _process_site,
                    site,
                    scraper,
                    None,
                    None,
                    run_id,
                    existing_by_site[site],
                    detail_limit,
                    hard_delete_removed,
                    shutdown_event,
                    checkpoint_batch_size,
                    etl_pool,
                ): site
                for site, (scraper, _) in active_scrapers.items()
            }
            for fut in as_completed(futures):
                site = futures[fut]
                site_outputs[site] = fut.result()
    finally:
        etl_pool.close()
        for scraper, owns in active_scrapers.values():
            if owns:
                scraper.close()
        if is_main_thread:
            if prev_sigterm is not None:
                signal.signal(signal.SIGTERM, prev_sigterm)
            if prev_sigint is not None:
                signal.signal(signal.SIGINT, prev_sigint)

    totals = {
        "inserted": 0,
        "updated": 0,
        "removed": 0,
        "reactivated": 0,
        "unchanged": 0,
        "details_fetched": 0,
        "failed_sites": 0,
    }
    site_reports: dict[str, dict[str, Any]] = {}
    changelog_events: list[dict[str, Any]] = []

    for site in target_sites:
        out = site_outputs[site]
        rep = out["report"]
        site_reports[site] = rep
        changelog_events.extend(out["changelog"])
        if rep["status"] == "failed":
            totals["failed_sites"] += 1
        else:
            for k in ("inserted", "updated", "removed", "reactivated", "unchanged", "details_fetched"):
                totals[k] += rep.get(k, 0)

    finished_at = utc_now_iso()
    has_detail_errs = any(sr.get("detail_errors") for sr in site_reports.values())
    if shutdown_event.is_set():
        run_status = "interrupted"
    elif totals["failed_sites"] > 0 or has_detail_errs:
        run_status = "partial_error"
    else:
        run_status = "success"

    try:
        with conn:
            conn.execute(
                """
                UPDATE etl_runs
                SET finished_at = ?, status = ?, inserted_count = ?, updated_count = ?,
                    removed_count = ?, reactivated_count = ?, unchanged_count = ?,
                    details_fetched_count = ?, failed_sites_count = ?, error_message = ?
                WHERE run_id = ?
                """,
                (
                    finished_at,
                    run_status,
                    totals["inserted"],
                    totals["updated"],
                    totals["removed"],
                    totals["reactivated"],
                    totals["unchanged"],
                    totals["details_fetched"],
                    totals["failed_sites"],
                    json.dumps(
                        {
                            s: (
                                sr.get("error_message")
                                or (f"{len(sr['detail_errors'])} detail error(s)" if sr.get("detail_errors") else sr.get("status"))
                            )
                            for s, sr in site_reports.items()
                            if sr["status"] not in ("success",)
                        },
                        ensure_ascii=False,
                    )
                    if run_status != "success"
                    else None,
                    run_id,
                ),
            )

        _export_active_snapshot(conn, out_json, run_id, finished_at, run_status)

        report = {
            "run_id": run_id,
            "started_at": started_at,
            "finished_at": finished_at,
            "status": run_status,
            "totals": totals,
            "sites": site_reports,
            "changelog": changelog_events,
        }
        if rebuild_index:
            try:
                from backend.search_index import rebuild_search_index

                indexed = rebuild_search_index(conn)
                report["indexed_listings"] = indexed
                logger.info("Rebuilt search index (%d active listings)", indexed)
            except Exception as exc:
                logger.warning("Failed to rebuild search index: %s", exc)
                report["index_error"] = f"{type(exc).__name__}: {exc}"
        _atomic_write_text(report_json, json.dumps(report, indent=2, ensure_ascii=False))
        logger.info("Completed ETL run #%d (%s): %s", run_id, run_status, totals)
        return report
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Single-mode parallel ETL crawler across Indian used-car dealers."
    )
    parser.add_argument(
        "--sites",
        nargs="+",
        choices=list(CRAWLER_REGISTRY.keys()),
        default=list(CRAWLER_REGISTRY.keys()),
        help="Optional subset of dealer modules to run/debug (default: all modules).",
    )
    parser.add_argument(
        "--db-url",
        default=DEFAULT_DATABASE_URL,
        help="PostgreSQL connection URL (defaults to DATABASE_URL env var).",
    )
    parser.add_argument("--out", type=Path, default=Path("data/listings.json"), help="Active inventory JSON snapshot path.")
    parser.add_argument("--report", type=Path, default=Path("data/etl_report.json"), help="Run diagnostics and changelog JSON path.")
    parser.add_argument("--log-file", type=Path, default=Path("data/logs/etl.log"), help="Rotating log file path.")
    parser.add_argument("--site-workers", type=int, default=8, help="Concurrent dealer modules to run in parallel.")
    parser.add_argument("--detail-limit", type=int, default=None, help="Optional cap on new/changed detail fetches per dealer.")
    parser.add_argument("--delay", type=float, default=None, help="Override per-request delay in seconds.")
    parser.add_argument("--hard-delete-removed", action="store_true", help="Delete removed rows instead of marking etl_state='removed'.")
    parser.add_argument("--skip-index", action="store_true", help="Skip rebuilding car_search_index at the end of ETL.")
    args = parser.parse_args()

    configure_logging(log_file=args.log_file)
    report = run_etl(
        db_url=args.db_url,
        out_json=args.out,
        report_json=args.report,
        log_file=args.log_file,
        sites=args.sites,
        site_workers=args.site_workers,
        detail_limit=args.detail_limit,
        delay_override=args.delay,
        hard_delete_removed=args.hard_delete_removed,
        rebuild_index=not args.skip_index,
    )
    if report["status"] == "interrupted":
        sys.exit(130)


if __name__ == "__main__":
    main()
