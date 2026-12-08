"""Build data/mileage_reference.json incrementally from cached entries, dealer specs, Spinny VDPs, and Gemini ARAI lookup."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.db import connect_postgres
from backend.efficiency import (
    carwale_slug as _carwale_slug,
    normalize_carwale_fuel as _normalize_carwale_fuel,
    normalize_carwale_trans as _normalize_carwale_trans,
    parse_carwale_mileage_page as _parse_carwale_mileage_page,
    parse_efficiency_text,
    parse_spinny_vdp_efficiency as _parse_spinny_vdp_efficiency,
    sanity_ok as _sanity_ok,
)

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://carvault:carvault@127.0.0.1:5432/carvault").strip()
OUT_PATH = ROOT_DIR / "data" / "mileage_reference.json"
GATEWAY_URL = os.getenv("GEMINI_GATEWAY_URL", "http://127.0.0.1:17000/v1/chat/completions")
GATEWAY_KEY = os.getenv("GEMINI_API_KEY", "gateway-local")
MODEL_NAME = (
    os.getenv("GEMINI_MILEAGE_MODEL")
    or os.getenv("MILEAGE_LLM_MODEL")
    or "gemini-3.8-flash"
)
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_BASE_URL = os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}

_SOURCE_PRIORITY = {
    "carwale_vdp": 0,
    "carwale_mileage": 1,
    "spinny_vdp": 2,
    "dealer_specs": 3,
    "arai_reference": 4,
}


def _default_llm_query(prompt: str) -> str:
    """Query the local Gemini gateway, falling back to Anthropic if configured."""
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            resp = httpx.post(
                GATEWAY_URL,
                headers={"Authorization": f"Bearer {GATEWAY_KEY}", "Content-Type": "application/json"},
                json={
                    "model": MODEL_NAME,
                    "messages": [{"role": "user", "content": prompt}],
                    "response_format": {"type": "json_object"},
                    "temperature": 0.1,
                },
                timeout=60.0,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]
        except Exception as gw_exc:
            last_exc = gw_exc
            if attempt < 2 and (
                isinstance(gw_exc, httpx.TransportError)
                or (isinstance(gw_exc, httpx.HTTPStatusError) and gw_exc.response.status_code >= 500)
            ):
                time.sleep(0.5 * (2**attempt))
                continue
            break

    if not ANTHROPIC_API_KEY:
        assert last_exc is not None
        raise last_exc

    for attempt in range(3):
        try:
            ant_resp = httpx.post(
                f"{ANTHROPIC_BASE_URL.rstrip('/')}/v1/messages",
                headers={
                    "Content-Type": "application/json",
                    "x-api-key": ANTHROPIC_API_KEY,
                    "anthropic-version": "2023-06-01",
                },
                json={
                    "model": ANTHROPIC_MODEL,
                    "max_tokens": 2048,
                    "thinking": {"type": "disabled"},
                    "messages": [{"role": "user", "content": prompt}],
                },
                timeout=60.0,
            )
            ant_resp.raise_for_status()
            blocks = ant_resp.json().get("content") or []
            content = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            m_obj = re.search(r"\{.*\}", content, re.S)
            return m_obj.group(0) if m_obj else content
        except Exception as ant_exc:
            if attempt < 2 and (
                isinstance(ant_exc, httpx.TransportError)
                or (isinstance(ant_exc, httpx.HTTPStatusError) and ant_exc.response.status_code >= 500)
            ):
                time.sleep(0.5 * (2**attempt))
                continue
            raise
    raise RuntimeError("LLM query failed")


def _atomic_write_json(out_path: Path, payload: dict[str, Any]) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".mileage_ref_", suffix=".tmp", dir=str(out_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, indent=2, sort_keys=True))
        os.replace(tmp_name, out_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def build_mileage_reference(
    conn: Any,
    *,
    out_path: Path = OUT_PATH,
    force: bool = False,
    refresh_spinny: bool = False,
    refresh_ai: bool = False,
    llm_query_fn: Callable[[str], str] | None = None,
    spinny_fetch_fn: Callable[[str, str], tuple[float | None, str | None]] | None = None,
) -> dict[str, Any]:
    """Build or incrementally update mileage_reference.json from cache, specs, Spinny VDPs, and LLM."""
    exact: dict[str, dict[str, Any]] = {}
    fallback_buckets: dict[str, list[tuple[float, str, str, str]]] = {}
    evaluated_null: set[str] = set()

    # 0. Seed from existing cache unless --force is requested
    cached_exact_count = 0
    cached_fallback_count = 0
    cached_null_count = 0
    if not force and out_path.exists():
        try:
            existing = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"[0/3] Warning: could not read existing cache {out_path}: {exc}", flush=True)
            existing = {}

        if isinstance(existing, dict):
            for k_ex, entry in (existing.get("exact") or {}).items():
                if not isinstance(entry, dict):
                    continue
                src = str(entry.get("source") or "")
                if src == "spinny_vdp" and refresh_spinny:
                    continue
                if src == "arai_reference" and refresh_ai:
                    continue
                copied: dict[str, Any] = {}
                if entry.get("value") is not None and entry.get("unit"):
                    copied["value"] = entry["value"]
                    copied["unit"] = entry["unit"]
                    copied["source"] = src or "arai_reference"
                if entry.get("arai_value") is not None and entry.get("arai_unit"):
                    copied["arai_value"] = entry["arai_value"]
                    copied["arai_unit"] = entry["arai_unit"]
                    copied["arai_source"] = entry.get("arai_source") or copied.get("source") or "arai_reference"
                elif copied and copied.get("source") != "carwale_user":
                    copied["arai_value"] = copied["value"]
                    copied["arai_unit"] = copied["unit"]
                    copied["arai_source"] = copied["source"]
                if entry.get("user_value") is not None and entry.get("user_unit"):
                    copied["user_value"] = entry["user_value"]
                    copied["user_unit"] = entry["user_unit"]
                    copied["user_source"] = entry.get("user_source") or "carwale_mileage"
                if copied:
                    exact[str(k_ex).lower()] = copied
                    cached_exact_count += 1

            for k_fb, entry in (existing.get("fallback") or {}).items():
                if not isinstance(entry, dict):
                    continue
                src = str(entry.get("source") or "")
                if src == "spinny_vdp" and refresh_spinny:
                    continue
                if src == "arai_reference" and refresh_ai:
                    continue
                if entry.get("arai_value") is not None and entry.get("arai_unit"):
                    fallback_buckets.setdefault(str(k_fb).lower(), []).append(
                        (float(entry["arai_value"]), str(entry["arai_unit"]), str(entry.get("arai_source") or src or "arai_reference"), "arai")
                    )
                    cached_fallback_count += 1
                elif entry.get("value") is not None and entry.get("unit"):
                    fallback_buckets.setdefault(str(k_fb).lower(), []).append(
                        (float(entry["value"]), str(entry["unit"]), src or "arai_reference", "arai")
                    )
                    cached_fallback_count += 1
                if entry.get("user_value") is not None and entry.get("user_unit"):
                    fallback_buckets.setdefault(str(k_fb).lower(), []).append(
                        (float(entry["user_value"]), str(entry["user_unit"]), str(entry.get("user_source") or "carwale_mileage"), "user")
                    )

            if not refresh_ai:
                for k_null in existing.get("evaluated_null") or []:
                    if isinstance(k_null, str) and k_null.strip():
                        evaluated_null.add(k_null.strip().lower())
                cached_null_count = len(evaluated_null)

            print(
                f"[0/3] Loaded cache from {out_path.name}: "
                f"{cached_exact_count} exact, {cached_fallback_count} fallback, {cached_null_count} evaluated-null",
                flush=True,
            )

    def _record(
        make: str,
        model: str,
        fuel: str,
        trans: str | None,
        val: float,
        unit: str,
        src: str,
        kind: str = "arai",
    ) -> None:
        mk = make.strip().lower()
        md = model.strip().lower()
        fl = fuel.strip().lower()
        tr = (trans or "").strip().lower()
        if tr:
            k_exact = f"{mk}|{md}|{fl}|{tr}"
            entry = exact.setdefault(k_exact, {})
            if kind == "user":
                prev_src = str(entry.get("user_source") or "")
                if not prev_src or _SOURCE_PRIORITY.get(src, 9) <= _SOURCE_PRIORITY.get(prev_src, 9):
                    entry["user_value"] = val
                    entry["user_unit"] = unit
                    entry["user_source"] = src
                if "value" not in entry:
                    entry["value"] = val
                    entry["unit"] = unit
                    entry["source"] = src
            else:
                prev_src = str(entry.get("arai_source") or "")
                if not prev_src or _SOURCE_PRIORITY.get(src, 9) <= _SOURCE_PRIORITY.get(prev_src, 9):
                    entry["arai_value"] = val
                    entry["arai_unit"] = unit
                    entry["arai_source"] = src
                    entry["value"] = val
                    entry["unit"] = unit
                    entry["source"] = src
        k_fb = f"{mk}|{md}|{fl}"
        fallback_buckets.setdefault(k_fb, []).append((val, unit, src, kind))

    # 1. Existing dealer specs_json (carwale, carstreet, kamdhenucars, etc.)
    spec_rows = conn.execute(
        """
        SELECT DISTINCT ON (
            c.source,
            LOWER(c.make_norm),
            LOWER(c.model_norm),
            LOWER(c.fuel_norm),
            LOWER(COALESCE(c.transmission_norm, ''))
        )
               c.source, c.make_norm, c.model_norm, c.fuel_norm, c.transmission_norm, l.specs_json
        FROM car_search_index c
        JOIN listings l USING(source, listing_id)
        WHERE c.make_norm IS NOT NULL AND c.model_norm IS NOT NULL AND c.fuel_norm IS NOT NULL
          AND l.specs_json IS NOT NULL AND l.specs_json != '{}'
          AND l.specs_json ~* 'mileage|milege|arai|expected range|driving range|make slug|model slug'
        ORDER BY c.source,
                 LOWER(c.make_norm),
                 LOWER(c.model_norm),
                 LOWER(c.fuel_norm),
                 LOWER(COALESCE(c.transmission_norm, '')),
                 (CASE WHEN l.specs_json ~* 'arai mileage|user reported mileage' THEN 0 ELSE 1 END)
        """
    ).fetchall()
    cw_slug_map: dict[tuple[str, str], tuple[str, str]] = {}
    for r in spec_rows:
        if not (r["make_norm"] and r["model_norm"] and r["fuel_norm"]):
            continue
        try:
            specs = json.loads(r["specs_json"])
        except Exception:
            continue
        if not isinstance(specs, dict):
            continue

        is_cw = r["source"] == "carwale"
        if is_cw and specs.get("Make Slug") and specs.get("Model Slug"):
            cw_slug_map.setdefault(
                (r["make_norm"].strip().lower(), r["model_norm"].strip().lower()),
                (str(specs["Make Slug"]).strip(), str(specs["Model Slug"]).strip()),
            )
        spec_src = "carwale_vdp" if is_cw else "dealer_specs"

        if specs.get("ARAI Mileage"):
            val_a, unit_a = parse_efficiency_text(str(specs["ARAI Mileage"]), r["fuel_norm"])
            if val_a and unit_a:
                _record(r["make_norm"], r["model_norm"], r["fuel_norm"], r["transmission_norm"], val_a, unit_a, spec_src, "arai")
        if specs.get("User Reported Mileage"):
            val_u, unit_u = parse_efficiency_text(str(specs["User Reported Mileage"]), r["fuel_norm"])
            if val_u and unit_u:
                _record(r["make_norm"], r["model_norm"], r["fuel_norm"], r["transmission_norm"], val_u, unit_u, spec_src, "user")
        if r["fuel_norm"] == "electric" and specs.get("Expected Range"):
            val_e, unit_e = parse_efficiency_text(str(specs["Expected Range"]), "electric")
            if val_e and unit_e:
                _record(r["make_norm"], r["model_norm"], r["fuel_norm"], r["transmission_norm"], val_e, unit_e, spec_src, "arai")

        if not specs.get("ARAI Mileage") and not specs.get("User Reported Mileage"):
            raw_m = None
            for k, v in specs.items():
                kl = str(k).lower()
                if "mileage" in kl or "milege" in kl or "arai" in kl:
                    raw_m = str(v)
                    break
            if raw_m:
                val, unit = parse_efficiency_text(raw_m, r["fuel_norm"])
                if val and unit:
                    _record(r["make_norm"], r["model_norm"], r["fuel_norm"], r["transmission_norm"], val, unit, spec_src, "arai")

    print(f"[1/3] After dealer specs_json: {len(exact)} exact, {len(fallback_buckets)} (make,model,fuel) keys", flush=True)

    # 1b. CarWale model mileage pages (harvests ARAI + User Reported mileage per model)
    mm_rows = conn.execute(
        """
        SELECT DISTINCT make_norm, model_norm
        FROM car_search_index
        WHERE make_norm IS NOT NULL AND model_norm IS NOT NULL
        """
    ).fetchall()
    cw_models_to_fetch: list[tuple[str, str, str, str]] = []
    for mr in mm_rows:
        mk = mr["make_norm"].strip()
        md = mr["model_norm"].strip()
        mk_l, md_l = mk.lower(), md.lower()
        # Check if we already have user_value for any fuel of this (make, model)
        has_user = any(
            k.startswith(f"{mk_l}|{md_l}|") and any(e[3] == "user" for e in entries)
            for k, entries in fallback_buckets.items()
        )
        if not has_user or force:
            mk_slug, md_slug = cw_slug_map.get((mk_l, md_l), (_carwale_slug(mk), _carwale_slug(md)))
            cw_models_to_fetch.append((mk, md, mk_slug, md_slug))

    cw_hits = 0
    if cw_models_to_fetch and spinny_fetch_fn is None:
        print(f"[1b/3] Fetching {len(cw_models_to_fetch)} CarWale model mileage pages (ARAI + User Reported)...", flush=True)
        with httpx.Client(headers=HEADERS, follow_redirects=True, timeout=12.0, limits=httpx.Limits(max_connections=16)) as cw_client:
            def _fetch_cw_model(item: tuple[str, str, str, str]) -> tuple[str, str, list[tuple[str, str | None, str, float | None, float | None]]]:
                mk, md, mk_slug, md_slug = item
                url = f"https://www.carwale.com/{mk_slug}-cars/{md_slug}/mileage/"
                try:
                    resp = cw_client.get(url)
                    if resp.status_code == 200:
                        return mk, md, _parse_carwale_mileage_page(resp.text)
                except Exception:
                    pass
                return mk, md, []

            with ThreadPoolExecutor(max_workers=10) as pool:
                futs = [pool.submit(_fetch_cw_model, m) for m in cw_models_to_fetch]
                for fut in as_completed(futs):
                    mk, md, parsed_rows = fut.result()
                    if parsed_rows:
                        cw_hits += 1
                    for fl, tr, unit, arai_v, user_v in parsed_rows:
                        if arai_v is not None:
                            _record(mk, md, fl, tr, arai_v, unit, "carwale_mileage", "arai")
                        if user_v is not None:
                            _record(mk, md, fl, tr, user_v, unit, "carwale_mileage", "user")
        print(f"[1b/3] CarWale model mileage hits: {cw_hits}/{len(cw_models_to_fetch)}", flush=True)

    # 2. Deduplicated Spinny VDP harvest (incremental unless --force / --refresh-spinny)
    spinny_reps = conn.execute(
        """
        SELECT MIN(c.make_norm) AS make_norm,
               MIN(c.model_norm) AS model_norm,
               MIN(c.fuel_norm) AS fuel_norm,
               MIN(c.transmission_norm) AS transmission_norm,
               MIN(l.url) AS url
        FROM car_search_index c
        JOIN listings l USING(source, listing_id)
        WHERE c.source = 'spinny'
          AND c.make_norm IS NOT NULL AND c.model_norm IS NOT NULL AND c.fuel_norm IS NOT NULL
        GROUP BY LOWER(c.make_norm), LOWER(c.model_norm), LOWER(c.fuel_norm), LOWER(COALESCE(c.transmission_norm, ''))
        """
    ).fetchall()

    spinny_to_fetch: list[Any] = []
    spinny_cached = 0
    for row in spinny_reps:
        mk = row["make_norm"].strip().lower()
        md = row["model_norm"].strip().lower()
        fl = row["fuel_norm"].strip().lower()
        tr = (row["transmission_norm"] or "").strip().lower()
        already_cached = False
        if not force and not refresh_spinny:
            ex_entry = exact.get(f"{mk}|{md}|{fl}|{tr}") or {}
            if tr and ex_entry.get("arai_source") in ("spinny_vdp", "carwale_vdp", "carwale_mileage"):
                already_cached = True
            elif not tr and any(src in ("spinny_vdp", "carwale_vdp", "carwale_mileage") and kind != "user" for _, _, src, kind in fallback_buckets.get(f"{mk}|{md}|{fl}", [])):
                already_cached = True
        if already_cached:
            spinny_cached += 1
        else:
            spinny_to_fetch.append(row)

    print(
        f"[2/3] Spinny VDPs: {len(spinny_to_fetch)} new to fetch ({spinny_cached} cached)...",
        flush=True,
    )

    spinny_hits = 0
    if spinny_to_fetch:
        if spinny_fetch_fn is not None:
            for row in spinny_to_fetch:
                val, unit = spinny_fetch_fn(row["url"], row["fuel_norm"])
                if val and unit:
                    spinny_hits += 1
                    _record(
                        row["make_norm"],
                        row["model_norm"],
                        row["fuel_norm"],
                        row["transmission_norm"],
                        val,
                        unit,
                        "spinny_vdp",
                    )
        else:
            with httpx.Client(headers=HEADERS, follow_redirects=True, timeout=15.0, limits=httpx.Limits(max_connections=16)) as client:
                def _fetch_one(row: Any) -> tuple[Any, float | None, str | None]:
                    try:
                        resp = client.get(row["url"])
                        if resp.status_code == 200:
                            val, unit = _parse_spinny_vdp_efficiency(resp.text, row["fuel_norm"])
                            return row, val, unit
                    except Exception:
                        pass
                    return row, None, None

                with ThreadPoolExecutor(max_workers=10) as pool:
                    futs = [pool.submit(_fetch_one, r) for r in spinny_to_fetch]
                    for fut in as_completed(futs):
                        row, val, unit = fut.result()
                        if val and unit:
                            spinny_hits += 1
                            _record(
                                row["make_norm"],
                                row["model_norm"],
                                row["fuel_norm"],
                                row["transmission_norm"],
                                val,
                                unit,
                                "spinny_vdp",
                            )

    print(f"[2/3] Spinny VDP new hits: {spinny_hits}/{len(spinny_to_fetch)}; total keys: {len(fallback_buckets)}", flush=True)

    # 3. Identify genuinely unmapped (make, model, fuel) tuples across active listings
    all_mmf = conn.execute(
        """
        SELECT MIN(make_norm) AS make_norm,
               MIN(model_norm) AS model_norm,
               MIN(fuel_norm) AS fuel_norm,
               COUNT(*) AS cnt
        FROM car_search_index
        WHERE make_norm IS NOT NULL AND model_norm IS NOT NULL AND fuel_norm IS NOT NULL
        GROUP BY LOWER(make_norm), LOWER(model_norm), LOWER(fuel_norm)
        ORDER BY cnt DESC
        """
    ).fetchall()

    missing_mmf = []
    for r in all_mmf:
        k = f"{r['make_norm'].strip().lower()}|{r['model_norm'].strip().lower()}|{r['fuel_norm'].strip().lower()}"
        if k in fallback_buckets:
            continue
        if not force and not refresh_ai and k in evaluated_null:
            continue
        missing_mmf.append((r["make_norm"], r["model_norm"], r["fuel_norm"], r["cnt"]))

    if not missing_mmf:
        print("[3/3] All (make, model, fuel) tuples already cached — 0 LLM calls needed.", flush=True)
    else:
        print(f"[3/3] Querying AI for {len(missing_mmf)} new/unmapped (make, model, fuel) tuples (model={MODEL_NAME})", flush=True)
        query_fn = llm_query_fn or _default_llm_query
        batch_size = 35
        total_batches = (len(missing_mmf) + batch_size - 1) // batch_size
        for i in range(0, len(missing_mmf), batch_size):
            batch_num = i // batch_size + 1
            chunk = missing_mmf[i : i + batch_size]
            items_text = "\n".join(f"- {mk} | {md} | {fl}" for mk, md, fl, _ in chunk)
            prompt = (
                "Return official Indian ARAI, WLTP, or manufacturer-claimed fuel efficiency / EV range for each car below.\n"
                "Rules:\n"
                "- For petrol, diesel, and hybrid: give mileage in km/l (unit: 'kmpl'). Hybrids and plug-in hybrids MUST reflect hybrid efficiency.\n"
                "- For cng: give mileage in km/kg (unit: 'km/kg'). ONLY return a value if the model had a factory/OEM CNG variant; if it is an aftermarket CNG retrofit with no factory rating, set value to null.\n"
                "- For electric: give ARAI/WLTP driving range in km per full charge (unit: 'km_range').\n"
                "- For recent 2024-2026 Indian launches (e.g., Tata Sierra, Kia Carens Clavis) or luxury imports, use published ARAI/WLTP/OEM figures.\n"
                "- If a row is a motorcycle/commercial truck or genuinely unknown, set value to null.\n"
                "Return ONLY a JSON object: {\"items\": [{\"make\": ..., \"model\": ..., \"fuel\": ..., \"value\": <number|null>, \"unit\": \"kmpl\"|\"km/kg\"|\"km_range\"}]}\n\n"
                f"Cars:\n{items_text}"
            )
            try:
                content = query_fn(prompt)
                parsed = json.loads(content)
                resolved_cnt = 0
                for item in parsed.get("items") or []:
                    mk = str(item.get("make") or "").strip()
                    md = str(item.get("model") or "").strip()
                    fl = str(item.get("fuel") or "").strip().lower()
                    unit = str(item.get("unit") or "kmpl").strip()
                    val = _sanity_ok(item.get("value"), unit, fl)
                    if mk and md and fl:
                        k_ev = f"{mk.lower()}|{md.lower()}|{fl.lower()}"
                        if val is not None:
                            _record(mk, md, fl, None, val, unit, "arai_reference")
                            evaluated_null.discard(k_ev)
                            resolved_cnt += 1
                        else:
                            evaluated_null.add(k_ev)
                for mk, md, fl, _ in chunk:
                    k_ev = f"{mk.strip().lower()}|{md.strip().lower()}|{fl.strip().lower()}"
                    if k_ev not in fallback_buckets:
                        evaluated_null.add(k_ev)
                print(f"  Batch {batch_num}/{total_batches}: resolved {resolved_cnt}/{len(chunk)}", flush=True)
            except Exception as exc:
                print(f"  Batch {batch_num}/{total_batches} failed: {exc}", flush=True)

    # Collapse fallback_buckets to single representative (mean) per (make, model, fuel)
    fallback: dict[str, dict[str, Any]] = {}
    for k_fb, entries in fallback_buckets.items():
        arai_entries = [e for e in entries if e[3] != "user"]
        user_entries = [e for e in entries if e[3] == "user"]
        obj: dict[str, Any] = {}

        if arai_entries:
            arai_entries.sort(key=lambda e: _SOURCE_PRIORITY.get(e[2], 9))
            best_src = arai_entries[0][2]
            best_unit = arai_entries[0][1]
            same_vals = [e[0] for e in arai_entries if e[1] == best_unit and e[2] == best_src]
            avg_val = round(sum(same_vals) / len(same_vals), 2 if best_unit != "km_range" else 1)
            obj["arai_value"] = avg_val
            obj["arai_unit"] = best_unit
            obj["arai_source"] = best_src
            obj["value"] = avg_val
            obj["unit"] = best_unit
            obj["source"] = best_src

        if user_entries:
            user_entries.sort(key=lambda e: _SOURCE_PRIORITY.get(e[2], 9))
            u_src = user_entries[0][2]
            u_unit = user_entries[0][1]
            same_u = [e[0] for e in user_entries if e[1] == u_unit and e[2] == u_src]
            avg_u = round(sum(same_u) / len(same_u), 2 if u_unit != "km_range" else 1)
            obj["user_value"] = avg_u
            obj["user_unit"] = u_unit
            obj["user_source"] = u_src
            if "value" not in obj:
                obj["value"] = avg_u
                obj["unit"] = u_unit
                obj["source"] = u_src

        if obj:
            fallback[k_fb] = obj

    eval_null_list = sorted(evaluated_null - set(fallback.keys()))
    payload = {"exact": exact, "fallback": fallback, "evaluated_null": eval_null_list}
    _atomic_write_json(out_path, payload)
    print(
        f"Saved {out_path}: {len(exact)} exact keys, {len(fallback)} (make,model,fuel) fallback keys, {len(eval_null_list)} evaluated-null keys",
        flush=True,
    )
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Build or incrementally update data/mileage_reference.json.")
    parser.add_argument("--db-url", default=DATABASE_URL, help="PostgreSQL connection URL.")
    parser.add_argument("--out", default=str(OUT_PATH), help="Output path for mileage_reference.json.")
    parser.add_argument("--force", action="store_true", help="Ignore existing cache and rebuild Spinny VDPs + AI figures from scratch.")
    parser.add_argument("--refresh-spinny", action="store_true", help="Re-fetch all Spinny VDPs while keeping cached AI entries.")
    parser.add_argument("--refresh-ai", action="store_true", help="Re-evaluate all non-VDP/non-spec models via AI.")
    args = parser.parse_args()

    conn = connect_postgres(args.db_url)
    try:
        build_mileage_reference(
            conn,
            out_path=Path(args.out),
            force=args.force,
            refresh_spinny=args.refresh_spinny,
            refresh_ai=args.refresh_ai,
        )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
