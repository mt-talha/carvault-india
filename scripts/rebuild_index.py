#!/usr/bin/env python3
"""CLI helper to rebuild PostgreSQL car_search_index (normalizations, tsvector, pg_trgm, cohort deal scores)."""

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
from backend.search_index import rebuild_search_index

DEFAULT_DB_URL = os.getenv(
    "DATABASE_URL", "postgresql://carvault:carvault@127.0.0.1:5433/carvault"
).strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Rebuild PostgreSQL normalized search index.")
    parser.add_argument("--db-url", default=DEFAULT_DB_URL, help="PostgreSQL connection URL.")
    parser.add_argument("--docker", action="store_true", help="Run inside running carvault_backend container.")
    args = parser.parse_args()

    if args.docker:
        res = subprocess.run(["docker", "exec", "carvault_backend", "python3", "scripts/rebuild_index.py"])
        sys.exit(res.returncode)

    conn = connect_postgres(args.db_url)
    try:
        count = rebuild_search_index(conn)
        print(f"Rebuilt PostgreSQL car_search_index: {count} active listings indexed.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
