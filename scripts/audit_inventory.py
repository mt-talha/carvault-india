#!/usr/bin/env python3
"""Audit CarVault PostgreSQL inventory coverage, new unmapped models, and AI mileage gaps."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.db import connect_postgres

DEFAULT_DB_URL = os.getenv(
    "DATABASE_URL", "postgresql://carvault:carvault@127.0.0.1:5433/carvault"
).strip()
REF_PATH = ROOT_DIR / "data" / "mileage_reference.json"


def collect_audit(db_url: str | None = None, ref_path: Path = REF_PATH) -> dict[str, Any]:
    conn = connect_postgres(db_url or DEFAULT_DB_URL)
    try:
        has_idx = conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'car_search_index'"
        ).fetchone()
        if not has_idx:
            return {
                "ok": False,
                "error": "car_search_index table does not exist yet — run ETL crawl first.",
                "needs_ai_reingest": False,
                "unmapped_not_in_reference": [],
            }

        summary_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_indexed,
                COUNT(*) FILTER (WHERE is_primary_dedup = 1) AS unique_primary_cars,
                COUNT(*) FILTER (WHERE is_primary_dedup = 0) AS dedup_collapsed,
                COUNT(*) FILTER (WHERE availability IN ('sellable', 'reserved')) AS active_sellable_reserved,
                COUNT(*) FILTER (WHERE availability = 'sold') AS sold_count,
                COUNT(*) FILTER (WHERE efficiency_value IS NOT NULL) AS with_efficiency,
                COUNT(*) FILTER (WHERE arai_efficiency_value IS NOT NULL) AS with_arai_efficiency,
                COUNT(*) FILTER (WHERE user_efficiency_value IS NOT NULL) AS with_user_efficiency,
                COUNT(*) FILTER (WHERE efficiency_value IS NULL AND availability IN ('sellable', 'reserved')) AS missing_efficiency_active,
                COUNT(*) FILTER (WHERE deal_badge = 'Great Deal') AS great_deals,
                COUNT(*) FILTER (WHERE deal_badge = 'Fair Price') AS fair_price,
                COUNT(*) FILTER (WHERE deal_badge = 'Above Market') AS above_market,
                COUNT(*) FILTER (WHERE has_price_drop = 1 AND availability IN ('sellable', 'reserved')) AS price_drops,
                COUNT(*) FILTER (WHERE make_norm IS NOT NULL AND model_norm IS NOT NULL) AS with_make_model,
                COUNT(*) FILTER (WHERE body_type_norm IS NULL AND availability IN ('sellable', 'reserved')) AS null_body_type,
                COUNT(*) FILTER (WHERE fuel_norm IS NULL AND availability IN ('sellable', 'reserved')) AS null_fuel,
                COUNT(*) FILTER (WHERE transmission_norm IS NULL AND availability IN ('sellable', 'reserved')) AS null_transmission
            FROM car_search_index
            """
        ).fetchone()

        summary = dict(summary_row) if summary_row else {}
        tot = int(summary.get("total_indexed") or 0)
        eff = int(summary.get("with_efficiency") or 0)
        summary["efficiency_pct"] = round((eff / tot * 100.0), 2) if tot > 0 else 0.0

        last_run: dict[str, Any] | None = None
        site_status: list[dict[str, Any]] = []
        has_etl = conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'etl_runs'"
        ).fetchone()
        if has_etl:
            lr = conn.execute(
                """
                SELECT run_id, started_at, finished_at, status, inserted_count, updated_count,
                       removed_count, unchanged_count, details_fetched_count, failed_sites_count, error_message
                FROM etl_runs
                ORDER BY run_id DESC
                LIMIT 1
                """
            ).fetchone()
            if lr:
                last_run = dict(lr)
                sr_rows = conn.execute(
                    """
                    SELECT site, dealer_name, status, phase, extracted_count, inserted_count,
                           updated_count, removed_count, detail_errors_count, duration_ms, error_message
                    FROM site_runs
                    WHERE run_id = ?
                    ORDER BY extracted_count DESC
                    """,
                    (lr["run_id"],),
                ).fetchall()
                site_status = [dict(r) for r in sr_rows]

        # Active index counts by source
        source_rows = conn.execute(
            """
            SELECT source, dealer_type,
                   COUNT(*) AS active_count,
                   COUNT(*) FILTER (WHERE efficiency_value IS NOT NULL) AS eff_count,
                   COUNT(*) FILTER (WHERE deal_badge = 'Great Deal') AS great_deal_count
            FROM car_search_index
            WHERE availability IN ('sellable', 'reserved')
            GROUP BY source, dealer_type
            ORDER BY active_count DESC
            """
        ).fetchall()
        source_breakdown = [dict(r) for r in source_rows]

        # Reference table comparison: detect genuinely new (make, model, fuel) tuples absent from mileage_reference.json
        ref_fallback: dict[str, Any] = {}
        evaluated_null_keys: set[str] = set()
        ref_exact_count = 0
        if ref_path.exists():
            try:
                ref_data = json.loads(ref_path.read_text(encoding="utf-8"))
                ref_fallback = ref_data.get("fallback") or {}
                evaluated_null_keys = {str(k).lower() for k in (ref_data.get("evaluated_null") or [])}
                ref_exact_count = len(ref_data.get("exact") or {})
            except Exception:
                ref_fallback = {}
                evaluated_null_keys = set()

        mmf_rows = conn.execute(
            """
            SELECT LOWER(c.make_norm) AS mk,
                   LOWER(c.model_norm) AS md,
                   LOWER(c.fuel_norm) AS fl,
                   MIN(c.make_norm) AS make_display,
                   MIN(c.model_norm) AS model_display,
                   MIN(c.fuel_norm) AS fuel_display,
                   COUNT(*) AS cnt,
                   COUNT(*) FILTER (WHERE c.efficiency_value IS NULL) AS missing_eff_cnt,
                   MIN(l.title) AS sample_title
            FROM car_search_index c
            JOIN listings l USING(source, listing_id)
            WHERE c.availability IN ('sellable', 'reserved')
              AND c.make_norm IS NOT NULL AND c.model_norm IS NOT NULL AND c.fuel_norm IS NOT NULL
            GROUP BY LOWER(c.make_norm), LOWER(c.model_norm), LOWER(c.fuel_norm)
            ORDER BY cnt DESC
            """
        ).fetchall()

        unmapped_not_in_ref: list[dict[str, Any]] = []
        evaluated_no_arai: list[dict[str, Any]] = []
        missing_eff_models: list[dict[str, Any]] = []
        for r in mmf_rows:
            k = f"{r['mk']}|{r['md']}|{r['fl']}"
            entry = {
                "key": k,
                "make": r["make_display"],
                "model": r["model_display"],
                "fuel": r["fuel_display"],
                "count": int(r["cnt"]),
                "missing_eff_count": int(r["missing_eff_cnt"]),
                "sample_title": r["sample_title"],
            }
            if k not in ref_fallback:
                if k in evaluated_null_keys:
                    evaluated_no_arai.append(entry)
                else:
                    unmapped_not_in_ref.append(entry)
            if int(r["missing_eff_cnt"]) > 0:
                missing_eff_models.append(entry)

        null_body_rows = conn.execute(
            """
            SELECT MIN(l.title) AS sample_title,
                   MIN(c.make_norm) AS make,
                   MIN(c.model_norm) AS model,
                   COUNT(*) AS cnt
            FROM car_search_index c
            JOIN listings l USING(source, listing_id)
            WHERE c.availability IN ('sellable', 'reserved') AND c.body_type_norm IS NULL
            GROUP BY LOWER(COALESCE(c.make_norm, '')), LOWER(COALESCE(c.model_norm, ''))
            ORDER BY cnt DESC
            LIMIT 25
            """
        ).fetchall()

        null_fuel_rows = conn.execute(
            """
            SELECT l.source, l.listing_id, l.title
            FROM car_search_index c
            JOIN listings l USING(source, listing_id)
            WHERE c.availability IN ('sellable', 'reserved') AND c.fuel_norm IS NULL
            ORDER BY l.updated_at DESC
            LIMIT 25
            """
        ).fetchall()

        return {
            "ok": True,
            "summary": summary,
            "reference_keys": {
                "exact": ref_exact_count,
                "fallback": len(ref_fallback),
                "evaluated_null": len(evaluated_null_keys),
            },
            "needs_ai_reingest": len(unmapped_not_in_ref) > 0,
            "unmapped_not_in_reference": unmapped_not_in_ref,
            "evaluated_no_arai": evaluated_no_arai,
            "missing_efficiency_models": missing_eff_models[:40],
            "unmapped_body_models": [dict(r) for r in null_body_rows],
            "unmapped_fuel_samples": [dict(r) for r in null_fuel_rows],
            "source_breakdown": source_breakdown,
            "last_run": last_run,
            "site_status": site_status,
        }
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit PostgreSQL inventory & AI mileage coverage.")
    parser.add_argument("--db-url", default=DEFAULT_DB_URL, help="PostgreSQL connection URL.")
    parser.add_argument("--docker", action="store_true", help="Execute audit inside carvault_backend container.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    args = parser.parse_args()

    if args.docker:
        cmd = ["docker", "exec", "carvault_backend", "python3", "scripts/audit_inventory.py"]
        if args.json:
            cmd.append("--json")
        res = subprocess.run(cmd)
        sys.exit(res.returncode)

    report = collect_audit(db_url=args.db_url)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return

    if not report.get("ok"):
        print(f"ERROR: {report.get('error')}")
        sys.exit(1)

    s = report["summary"]
    print(f"Indexed: {s['total_indexed']} ({s['active_sellable_reserved']} active sellable/reserved)")
    print(
        f"Efficiency coverage: {s['with_efficiency']}/{s['total_indexed']} ({s['efficiency_pct']}%) | "
        f"Missing active: {s['missing_efficiency_active']} | Reference keys: {report['reference_keys']['fallback']}"
    )
    print(
        f"Deal scores: {s['great_deals']} Great Deal | {s['fair_price']} Fair Price | "
        f"{s['above_market']} Above Market | {s['price_drops']} Price Drops"
    )
    print(
        f"NULL norms (active): body_type={s['null_body_type']} fuel={s['null_fuel']} transmission={s['null_transmission']}"
    )
    new_models = report["unmapped_not_in_reference"]
    eval_null = report.get("evaluated_no_arai") or []
    print(f"\nNew (make,model,fuel) tuples not yet evaluated by AI: {len(new_models)} (evaluated w/ no factory ARAI: {len(eval_null)})")
    for item in new_models[:15]:
        print(f"  - {item['make']} | {item['model']} | {item['fuel']} ({item['count']} cars) e.g. {item['sample_title']}")


if __name__ == "__main__":
    main()
