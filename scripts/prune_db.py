#!/usr/bin/env python3
"""Safely prune PostgreSQL inventory (and optionally session/mileage cache) before a clean re-crawl."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.db import connect_postgres

DEFAULT_DB_URL = os.getenv(
    "DATABASE_URL", "postgresql://carvault:carvault@127.0.0.1:5433/carvault"
).strip()

INVENTORY_TABLES = (
    "car_search_index",
    "price_history",
    "etl_changelog",
    "site_runs",
    "etl_runs",
    "listings",
)
SESSION_TABLES = ("chat_messages", "chat_history", "chat_sessions")


def prune_postgres(db_url: str, *, include_sessions: bool = False, clear_mileage_cache: bool = False) -> None:
    conn = connect_postgres(db_url)
    try:
        tables = list(INVENTORY_TABLES)
        if include_sessions:
            tables.extend(SESSION_TABLES)
        existing_rows = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
        ).fetchall()
        existing = {r["table_name"] for r in existing_rows}
        to_truncate = [t for t in tables if t in existing]
        if to_truncate:
            quoted = ", ".join(f'"{t}"' for t in to_truncate)
            conn.execute(f"TRUNCATE TABLE {quoted} RESTART IDENTITY CASCADE")
            conn.commit()
        print(f"Pruned PostgreSQL tables ({len(to_truncate)}): {', '.join(to_truncate) or 'none'}", flush=True)
    finally:
        conn.close()

    if clear_mileage_cache:
        ref_path = ROOT_DIR / "data" / "mileage_reference.json"
        if ref_path.exists():
            ref_path.unlink()
            print(f"Removed cached {ref_path}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Prune CarVault PostgreSQL database for a clean re-crawl.")
    parser.add_argument("--db-url", default=DEFAULT_DB_URL, help="PostgreSQL connection URL.")
    parser.add_argument("--docker", action="store_true", help="Run inside running carvault_backend container.")
    parser.add_argument("--include-sessions", action="store_true", help="Also wipe chat_sessions, chat_messages, and chat_history.")
    parser.add_argument("--clear-mileage-cache", action="store_true", help="Also delete data/mileage_reference.json.")
    args = parser.parse_args()

    if args.docker:
        cmd = ["docker", "exec", "carvault_backend", "python3", "scripts/prune_db.py"]
        if args.include_sessions:
            cmd.append("--include-sessions")
        if args.clear_mileage_cache:
            cmd.append("--clear-mileage-cache")
        res = subprocess.run(cmd)
        sys.exit(res.returncode)

    prune_postgres(
        args.db_url,
        include_sessions=args.include_sessions,
        clear_mileage_cache=args.clear_mileage_cache,
    )


if __name__ == "__main__":
    main()
