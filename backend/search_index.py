"""Normalized PostgreSQL search index + GIN tsvector/pg_trgm + Fair-Price Cohort Deal Score."""

from __future__ import annotations

import json
import re
import statistics
from pathlib import Path
from typing import Any

from backend.db import DbConnection
from backend.efficiency import parse_efficiency_text as _parse_eff_value
from backend.efficiency import parse_specs_dual_efficiency as _parse_specs_dual_efficiency
from backend.finance import estimate_monthly_emi
from backend.taxonomy import (
    AGGREGATOR_SOURCES,
    AUTO_ONLY_LUXURY_MAKES,
    AUTO_ONLY_MODELS,
    CITY_SYNONYMS,
    CITY_TO_METRO,
    COLOR_FAMILIES,
    DEALER_SEARCH_NAMES,
    MAKE_ALIASES,
    MODEL_BODY_MAP,
    RTO_CITY_PREFIXES,
    SEVEN_SEATER_MODELS,
    SOURCE_DEFAULT_CITY,
    STATE_TO_RTO,
    STATE_TO_RTO_MULTI,
)
from crawlers.base import infer_make_model, is_non_car_vehicle, normalize_registration_number, parse_year_from_text

PG_SEARCH_INDEX_SCHEMA = """
CREATE EXTENSION IF NOT EXISTS pg_trgm SCHEMA public;

CREATE TABLE IF NOT EXISTS car_search_index (
    source TEXT NOT NULL,
    listing_id TEXT NOT NULL,
    dealer_type TEXT NOT NULL,
    canonical_reg_no TEXT,
    dedup_group_id TEXT,
    is_primary_dedup INTEGER NOT NULL DEFAULT 1,
    duplicate_refs_json TEXT NOT NULL DEFAULT '[]',
    make_norm TEXT,
    model_norm TEXT,
    model_compact TEXT NOT NULL DEFAULT '',
    title_compact TEXT NOT NULL DEFAULT '',
    fuel_norm TEXT,
    is_cng INTEGER NOT NULL DEFAULT 0,
    is_hybrid INTEGER NOT NULL DEFAULT 0,
    transmission_norm TEXT,
    gearbox_detail TEXT,
    body_type_norm TEXT,
    city_norm TEXT,
    metro_norm TEXT,
    rto_state TEXT,
    availability TEXT NOT NULL,
    price_inr BIGINT,
    emi_est_inr INTEGER,
    savings_inr BIGINT,
    has_price_drop INTEGER NOT NULL DEFAULT 0,
    year INTEGER,
    kms INTEGER,
    owner_number INTEGER,
    is_certified INTEGER NOT NULL DEFAULT 0,
    color_norm TEXT,
    is_unregistered INTEGER NOT NULL DEFAULT 0,
    seating_capacity INTEGER,
    efficiency_value DOUBLE PRECISION,
    efficiency_unit TEXT,
    efficiency_source TEXT,
    arai_efficiency_value DOUBLE PRECISION,
    arai_efficiency_unit TEXT,
    arai_efficiency_source TEXT,
    user_efficiency_value DOUBLE PRECISION,
    user_efficiency_unit TEXT,
    user_efficiency_source TEXT,
    cohort_median_inr BIGINT,
    price_vs_market_pct DOUBLE PRECISION,
    deal_badge TEXT,
    cohort_size INTEGER,
    search_tsv TSVECTOR,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (source, listing_id)
);

ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS canonical_reg_no TEXT;
ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS dedup_group_id TEXT;
ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS is_primary_dedup INTEGER NOT NULL DEFAULT 1;
ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS duplicate_refs_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS arai_efficiency_value DOUBLE PRECISION;
ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS arai_efficiency_unit TEXT;
ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS arai_efficiency_source TEXT;
ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS user_efficiency_value DOUBLE PRECISION;
ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS user_efficiency_unit TEXT;
ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS user_efficiency_source TEXT;
ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS color_norm TEXT;
ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS is_unregistered INTEGER NOT NULL DEFAULT 0;
ALTER TABLE car_search_index ADD COLUMN IF NOT EXISTS seating_capacity INTEGER;

CREATE INDEX IF NOT EXISTS idx_csi_pg_avail_price ON car_search_index (availability, price_inr);
CREATE INDEX IF NOT EXISTS idx_csi_pg_primary ON car_search_index (is_primary_dedup, availability, price_inr);
CREATE INDEX IF NOT EXISTS idx_csi_pg_dedup ON car_search_index (dedup_group_id);
CREATE INDEX IF NOT EXISTS idx_csi_pg_avail_fuel_body ON car_search_index (availability, fuel_norm, body_type_norm);
CREATE INDEX IF NOT EXISTS idx_csi_pg_avail_city ON car_search_index (availability, city_norm, metro_norm);
CREATE INDEX IF NOT EXISTS idx_csi_pg_avail_make_model ON car_search_index (availability, make_norm, model_norm);
CREATE INDEX IF NOT EXISTS idx_csi_pg_avail_trans ON car_search_index (availability, transmission_norm);
CREATE INDEX IF NOT EXISTS idx_csi_pg_avail_body ON car_search_index (availability, body_type_norm);
CREATE INDEX IF NOT EXISTS idx_csi_pg_avail_metro ON car_search_index (availability, metro_norm);
CREATE INDEX IF NOT EXISTS idx_csi_pg_avail_dealer ON car_search_index (availability, dealer_type);
CREATE INDEX IF NOT EXISTS idx_csi_pg_avail_deal ON car_search_index (availability, deal_badge, price_vs_market_pct);
CREATE INDEX IF NOT EXISTS idx_csi_pg_avail_color ON car_search_index (availability, color_norm);
CREATE INDEX IF NOT EXISTS idx_csi_pg_avail_unreg ON car_search_index (availability, is_unregistered);
CREATE INDEX IF NOT EXISTS idx_csi_pg_avail_seats ON car_search_index (availability, seating_capacity);
CREATE INDEX IF NOT EXISTS idx_csi_pg_source ON car_search_index (availability, source);
CREATE INDEX IF NOT EXISTS idx_csi_pg_year_kms ON car_search_index (availability, year DESC, kms ASC);
CREATE INDEX IF NOT EXISTS idx_csi_pg_primary_make_low ON car_search_index (LOWER(make_norm), availability) WHERE is_primary_dedup = 1;
CREATE INDEX IF NOT EXISTS idx_csi_pg_primary_model_low ON car_search_index (LOWER(model_norm), availability) WHERE is_primary_dedup = 1;
CREATE INDEX IF NOT EXISTS idx_csi_pg_primary_deal ON car_search_index (price_vs_market_pct ASC, cohort_size DESC) WHERE is_primary_dedup = 1 AND deal_badge = 'Great Deal';
CREATE INDEX IF NOT EXISTS idx_csi_pg_primary_drop ON car_search_index (savings_inr DESC, year DESC) WHERE is_primary_dedup = 1 AND has_price_drop = 1;
CREATE INDEX IF NOT EXISTS idx_csi_pg_primary_user_eff ON car_search_index (user_efficiency_value DESC, year DESC) WHERE is_primary_dedup = 1 AND user_efficiency_value IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_csi_pg_primary_relevance ON car_search_index ((CASE WHEN availability = 'sellable' THEN 0 ELSE 1 END), is_certified DESC, has_price_drop DESC, (CASE WHEN year IS NULL THEN 1 ELSE 0 END), year DESC, kms ASC) WHERE is_primary_dedup = 1 AND availability IN ('sellable', 'reserved');
CREATE INDEX IF NOT EXISTS idx_csi_pg_tsv ON car_search_index USING GIN (search_tsv);
CREATE INDEX IF NOT EXISTS idx_csi_pg_model_trgm ON car_search_index USING GIN (model_compact public.gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_csi_pg_title_trgm ON car_search_index USING GIN (title_compact public.gin_trgm_ops);
"""

_BAD_MAKE_TOKENS = frozenset({
    "used", "pre-owned", "certified", "january", "february", "march", "april",
    "may", "june", "july", "august", "september", "october", "november", "december",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
})


def normalize_make(make: str | None, title: str = "") -> str | None:
    cleaned = " ".join((make or "").strip().split())
    low = cleaned.lower()
    if not cleaned or low in _BAD_MAKE_TOKENS or cleaned.isdigit():
        if title:
            inferred_mk, _ = infer_make_model(title)
            if inferred_mk:
                cleaned = inferred_mk
                low = cleaned.lower()
        if not cleaned or low in _BAD_MAKE_TOKENS or cleaned.isdigit():
            return None
    if low in MAKE_ALIASES:
        return MAKE_ALIASES[low]
    if cleaned.isupper() and len(cleaned) > 3:
        return cleaned.title()
    return cleaned


def normalize_model(make: str | None, model: str | None, title: str) -> str | None:
    t_low = title.lower()
    if "land cruiser" in t_low or "landcruiser" in t_low:
        return "Land Cruiser"
    if "range rover sport" in t_low:
        return "Range Rover Sport"
    if "range rover velar" in t_low:
        return "Range Rover Velar"
    if "range rover evoque" in t_low:
        return "Range Rover Evoque"
    if "discovery sport" in t_low:
        return "Discovery Sport"
    if "grand i10 nios" in t_low:
        return "Grand i10 Nios"
    if "grand i10" in t_low:
        return "Grand i10"
    if "grand vitara" in t_low:
        return "Grand Vitara"
    if "grand cherokee" in t_low:
        return "Grand Cherokee"
    if "innova crysta" in t_low:
        return "Innova Crysta"
    if "innova hycross" in t_low:
        return "Innova Hycross"
    if "swift dzire" in t_low:
        return "Swift Dzire"
    if "vitara brezza" in t_low:
        return "Vitara Brezza"
    if "urban cruiser" in t_low:
        return "Urban Cruiser"
    if "wagon r" in t_low or "wagonr" in t_low:
        return "Wagon R"
    if "xuv 3xo" in t_low or "xuv3xo" in t_low:
        return "XUV 3XO"
    if "zs ev" in t_low:
        return "ZS EV"
    if "s cross" in t_low or "s-cross" in t_low:
        return "S-Cross"
    if "santa fe" in t_low:
        return "Santa Fe"
    if "be 6" in t_low:
        return "BE 6"
    if "hummer ev" in t_low:
        return "Hummer EV SUV"
    if "curvv ice" in t_low or (model and model.strip().lower() == "curvv ice"):
        return "Curvv"
    if model:
        m_low = " ".join(model.strip().lower().split())
        if m_low in ("3-series", "3 series"):
            return "3 Series"
        if m_low in ("5-series", "5 series"):
            return "5 Series"
        if m_low in ("7-series", "7 series"):
            return "7 Series"
        if m_low in ("6-series gt", "6 series gt"):
            return "6 Series GT"
        if m_low in ("3-series gt", "3 series gt"):
            return "3 Series GT"
        if m_low == "aspire" and make and "ford" in make.lower():
            return "Figo Aspire"
        if m_low == "vista" and make and "tata" in make.lower():
            return "Indica Vista"
    if not model or model.strip().lower() in ("benz", "garage", "garages", "rover", "motors") or model.strip().isdigit():
        _, inferred_md = infer_make_model(title)
        if inferred_md and inferred_md.lower() not in ("benz", "garage", "garages", "rover", "motors"):
            model = inferred_md
    if not model:
        return None
    cleaned = " ".join(model.strip().split())
    if cleaned.isupper() and len(cleaned) > 3:
        return cleaned.title()
    return cleaned


def normalize_color(color: str | None) -> str | None:
    raw = " ".join((color or "").strip().lower().split())
    if not raw or raw in ("na", "n/a", "none", "-", "other", "not specified"):
        return None
    for family, tokens in COLOR_FAMILIES.items():
        if any(tok in raw for tok in tokens):
            return family
    return raw


def normalize_is_unregistered(
    rto: str | None,
    registration_number: str | None = None,
    registration_type: str | None = None,
    title: str = "",
) -> int:
    hay = " ".join(p for p in (rto or "", registration_number or "", registration_type or "", title) if p).lower()
    if re.search(r"\bun[\s-]*reg(?:istered)?\b|\bnew\s+vehicle\b|\bapplied\s+for\b", hay):
        return 1
    return 0


def normalize_seating_capacity(title: str, model_norm: str | None, specs_text: str) -> int | None:
    m_low = (model_norm or "").strip().lower()
    if m_low in SEVEN_SEATER_MODELS:
        return 7
    hay = f"{title} {specs_text}".lower()
    if re.search(r"\b7[\s-]*(?:seater|str|seat|seats|persons?)\b|\b(?:seats|seating\s*capacity)\s*:\s*7\b", hay):
        return 7
    m = re.search(r"\b(?:seats|seating\s*capacity)\s*:\s*([2-9])\b|\b([2-9])[\s-]*(?:seater|str)\b", hay)
    if m:
        val = int(m.group(1) or m.group(2))
        if 2 <= val <= 9:
            return val
    return None


def _extract_fuel_from_extras(specs_json: str | None, description: str | None) -> str | None:
    if specs_json and specs_json != "{}":
        try:
            specs = json.loads(specs_json)
            if isinstance(specs, dict):
                for k, v in specs.items():
                    kl = str(k).lower()
                    if kl in ("fuel type", "fuel") and v:
                        return str(v)
        except Exception:
            pass
    if description:
        found = re.findall(r"\b(petrol|diesel|electric|hybrid|cng)\b", description, flags=re.I)
        unique = {f.lower() for f in found}
        if len(unique) == 1:
            return next(iter(unique))
    return None


def normalize_fuel(
    fuel: str | None,
    title: str = "",
    specs_json: str | None = None,
    description: str | None = None,
) -> tuple[str | None, int, int]:
    fuel = fuel or _extract_fuel_from_extras(specs_json, description)
    if fuel and (fuel.strip().isdigit() or fuel.strip().lower() in ("na", "n/a", "none", "-")):
        fuel = None
    t_low = (title or "").lower()
    if t_low and not re.search(r"\b(?:ice|petrol|diesel|cng)\b", t_low):
        if re.search(
            r"\b(?:curvv\.?\s*ev|nexon\.?\s*ev|tiago\.?\s*ev|tigor\.?\s*ev|punch\.?\s*ev|xuv\s*400|zs\s*ev|be\s*6|xev\s*9e|e-?tron|taycan|eqs|eqb|eqe|ix1|ix50|i7|cyberster|windsor|comet)\b",
            t_low,
        ) or (re.search(r"\bev\b", t_low) and not re.search(r"\b(?:hev|phev|rev|mhev)\b", t_low)):
            return "electric", 0, 0
    if not fuel and title:
        if re.search(r"\b(?:[a-z]{1,3})?\d{3}h\b|\bhybrid\b", t_low):
            return "hybrid", 0, 1
        if re.search(r"\b(?:ev|xev|taycan|eqs|eqb|eqe|ix1|ix50|i7|cyberster|e-tron|etron|seal|atto|vf7|windsor|comet)\b", t_low):
            return "electric", 0, 0
        if re.search(r"\bcng\b|flexi\s*green", t_low):
            return "cng", 1, 0
        if re.search(r"\bdiesel\b|\(d\)|\bd[345]\b|\b(?:[cegsv]\d{2,3}|gl[a-z]?\d{2,3}|cl[a-z]?\d{2,3}|\d{2,3})(?:l)?d\b|\bcooper\s+d\b|\b(?:cdi|crdi|tdci|zdi|vdi|dsg\s*tdi|tdi)\b", t_low):
            return "diesel", 0, 0
        if re.search(r"\bpetrol\b|\(p\)|\b(?:\d{2,3}i|m\d{3}i|(?!e20\b)[cegs]\d{2,3}|gl[a-z]\d{2,3}|amg|tsi|tfsi|m[2345]|v8|cooper\s+s)\b", t_low):
            return "petrol", 0, 0
    if not fuel:
        return None, 0, 0
    f = fuel.strip().lower()
    is_cng = 1 if "cng" in f else 0
    is_hybrid = 1 if ("hybri" in f or ("petrol" in f and "electric" in f)) else 0
    if is_hybrid:
        return "hybrid", is_cng, 1
    if "electric" in f:
        return "electric", is_cng, is_hybrid
    if f in ("cng",) or ("cng" in f and "petrol" not in f):
        return "cng", 1, is_hybrid
    if "diesel" in f:
        return "diesel", is_cng, is_hybrid
    if "petrol" in f:
        if title and re.search(r"\b(?:220d|250d|300d|320d|330d|350d|400d|530d|tdi)\b", title, flags=re.I) and "petrol" not in title.lower():
            return "diesel", is_cng, is_hybrid
        return "petrol", is_cng, is_hybrid
    return f, is_cng, is_hybrid


def normalize_transmission(
    trans: str | None,
    title: str = "",
    make_norm: str | None = None,
    fuel_norm: str | None = None,
) -> tuple[str | None, str | None]:
    if not trans:
        t_low = title.lower()
        if re.search(
            r"\b(?:\d*dct|at|amt|ags|ivt|cvt|ecvt|e-cvt|dsg|pdk|imt|auto|automatic|steptronic|tiptronic|9g-tronic|7g-tronic|s-tronic|xza|vrs|gti)\b",
            t_low,
        ):
            return "automatic", None
        if re.search(r"\b(?:mt|manual)\b", t_low):
            return "manual", None
        if (
            fuel_norm in ("electric", "hybrid")
            or (make_norm in AUTO_ONLY_LUXURY_MAKES)
            or any(m in t_low for m in AUTO_ONLY_MODELS)
        ):
            return "automatic", None
        return None, None
    t = " ".join(trans.strip().split())
    low = t.lower()
    if any(
        k in low
        for k in (
            "auto", "cvt", "dct", "dsg", "pdk", "amt", "tiptronic", "tronic",
            "steptronic", "speedshift", "imt", "double-clutch", "1-speed",
        )
    ):
        detail = t if low != "automatic" else None
        return "automatic", detail
    if "manual" in low:
        detail = t if low != "manual" else None
        return "manual", detail
    return low, t


def normalize_body_type(body_type: str | None, model_norm: str | None, title: str) -> str | None:
    if model_norm:
        m_low = model_norm.lower()
        if m_low in MODEL_BODY_MAP and MODEL_BODY_MAP[m_low] == "muv":
            return "muv"
    if body_type:
        b = " ".join(body_type.strip().lower().split())
        if "convertible" in b or "cabriolet" in b or "roadster" in b:
            return "convertible"
        if "coupe" in b and "suv" not in b:
            return "coupe"
        if "suv" in b:
            return "suv"
        if "sedan" in b:
            return "sedan"
        if "hatch" in b:
            return "hatchback"
        if "muv" in b or "mpv" in b:
            return "muv"
        if "crossover" in b:
            return "crossover"

    title_low = title.lower()
    if model_norm:
        m_low = model_norm.lower()
        if m_low in MODEL_BODY_MAP:
            return MODEL_BODY_MAP[m_low]
    # Scan longer model keys first
    for key in sorted(MODEL_BODY_MAP.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(key)}\b", title_low):
            return MODEL_BODY_MAP[key]
    return None


def _normalize_rto_state_val(rto: str | None) -> str | None:
    raw = " ".join((rto or "").strip().split())
    if not raw:
        return None
    low = raw.lower()
    if "unreg" in low:
        return None
    if low in STATE_TO_RTO:
        return STATE_TO_RTO[low]
    for state_name in sorted(STATE_TO_RTO.keys(), key=len, reverse=True):
        if state_name in low:
            return STATE_TO_RTO[state_name]
    rto_clean = re.sub(r"[^A-Z0-9]", "", raw.upper())
    if rto_clean:
        m = re.match(r"^([A-Z]{2})", rto_clean)
        if m:
            return m.group(1)
    return None


def normalize_location(
    location: str | None,
    rto: str | None,
    source: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    loc_low = (location or "").lower()
    city_norm: str | None = None
    for alias, canon in sorted(CITY_SYNONYMS.items(), key=lambda kv: len(kv[0]), reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", loc_low):
            city_norm = canon
            break

    rto_state = _normalize_rto_state_val(rto)
    rto_clean = re.sub(r"[^A-Z0-9]", "", (rto or "").upper())

    if not city_norm and source and source in SOURCE_DEFAULT_CITY:
        city_norm = SOURCE_DEFAULT_CITY[source]

    if not city_norm and rto_clean:
        for pfx in sorted(RTO_CITY_PREFIXES.keys(), key=len, reverse=True):
            if rto_clean.startswith(pfx):
                city_norm = RTO_CITY_PREFIXES[pfx]
                break
        if not city_norm and rto_state == "CH":
            city_norm = "chandigarh"
        elif not city_norm and rto_state == "DL":
            city_norm = "delhi"

    if not city_norm and location and source in AGGREGATOR_SOURCES:
        parts = [p.strip() for p in location.split(",") if p.strip()]
        if parts:
            cand = parts[-1].lower()
            if (
                cand
                and cand not in STATE_TO_RTO
                and cand not in ("india", "available", "not available")
                and re.fullmatch(r"[a-z][a-z\s-]{2,28}", cand)
            ):
                city_norm = re.sub(r"\s+", " ", cand).strip()

    metro_norm = CITY_TO_METRO.get(city_norm, city_norm) if city_norm else None
    if not metro_norm and "delhi ncr" in loc_low:
        metro_norm = "delhi-ncr"
    return city_norm, metro_norm, rto_state


def normalize_availability(status: str | None) -> str:
    s = (status or "Available").strip().lower()
    if s == "sold":
        return "sold"
    if s in ("booked", "upcoming", "reserved"):
        return "reserved"
    return "sellable"


def _seating_search_tags(title: str, model_norm: str | None, specs_text: str) -> str:
    """Append canonical '7 seater 7str' tokens when title/specs/model indicate a 7-seater."""
    m_low = (model_norm or "").strip().lower()
    if m_low in SEVEN_SEATER_MODELS:
        return "7 seater 7str"
    hay = f"{title} {specs_text}".lower()
    if re.search(r"\b7[\s-]*(?:seater|str|seat|seats|persons?)\b|\b(?:seats|seating\s*capacity)\s*:\s*7\b", hay):
        return "7 seater 7str"
    return ""


def _flatten_json_text(raw_json: str | None) -> str:
    if not raw_json:
        return ""
    try:
        parsed: Any = json.loads(raw_json)
    except Exception:
        return raw_json
    parts: list[str] = []
    if isinstance(parsed, dict):
        for k, v in parsed.items():
            if isinstance(v, list):
                parts.append(f"{k}: " + " ".join(str(x) for x in v))
            else:
                parts.append(f"{k}: {v}")
    elif isinstance(parsed, list):
        parts.extend(str(x) for x in parsed)
    else:
        parts.append(str(parsed))
    return " ".join(parts)


MILEAGE_REF_PATH = Path(__file__).resolve().parent.parent / "data" / "mileage_reference.json"


def _load_mileage_reference() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    if not MILEAGE_REF_PATH.exists():
        return {}, {}
    try:
        data = json.loads(MILEAGE_REF_PATH.read_text(encoding="utf-8"))
        return data.get("exact") or {}, data.get("fallback") or {}
    except Exception:
        return {}, {}


def _resolve_dual_efficiency(
    specs_json: str | None,
    make_norm: str | None,
    model_norm: str | None,
    fuel_norm: str | None,
    trans_norm: str | None,
    exact_ref: dict[str, dict[str, Any]],
    fallback_ref: dict[str, dict[str, Any]],
) -> tuple[
    float | None, str | None, str | None,
    float | None, str | None, str | None,
    float | None, str | None, str | None,
]:
    """Return (eff_val, eff_unit, eff_src, arai_val, arai_unit, arai_src, user_val, user_unit, user_src)."""
    sp_arai_v, sp_arai_u, sp_user_v, sp_user_u = _parse_specs_dual_efficiency(specs_json, fuel_norm)

    arai_val: float | None = sp_arai_v
    arai_unit: str | None = sp_arai_u
    arai_src: str | None = "dealer_specs" if sp_arai_v is not None else None

    user_val: float | None = sp_user_v
    user_unit: str | None = sp_user_u
    user_src: str | None = "carwale_vdp" if sp_user_v is not None else None

    if make_norm and model_norm and fuel_norm:
        mk = make_norm.strip().lower()
        md = model_norm.strip().lower()
        fl = fuel_norm.strip().lower()
        tr = (trans_norm or "").strip().lower()
        candidates = []
        if tr:
            hit_ex = exact_ref.get(f"{mk}|{md}|{fl}|{tr}")
            if hit_ex:
                candidates.append(hit_ex)
        hit_fb = fallback_ref.get(f"{mk}|{md}|{fl}")
        if hit_fb:
            candidates.append(hit_fb)

        for hit in candidates:
            if arai_val is None:
                a_raw = hit.get("arai_value") if hit.get("arai_value") is not None else (
                    hit.get("value") if hit.get("source") != "carwale_user" else None
                )
                if a_raw is not None:
                    arai_val = float(a_raw)
                    arai_unit = str(hit.get("arai_unit") or hit.get("unit") or "kmpl")
                    arai_src = str(hit.get("arai_source") or hit.get("source") or "arai_reference")
            if user_val is None and hit.get("user_value") is not None:
                user_val = float(hit["user_value"])
                user_unit = str(hit.get("user_unit") or hit.get("unit") or "kmpl")
                user_src = str(hit.get("user_source") or "carwale_mileage")

    # Guardrail: never attach ICE kmpl user mileage to EVs
    if fuel_norm == "electric" and user_unit != "km_range":
        user_val, user_unit, user_src = None, None, None

    if arai_val is not None and arai_unit is not None:
        return arai_val, arai_unit, arai_src, arai_val, arai_unit, arai_src, user_val, user_unit, user_src
    if user_val is not None and user_unit is not None:
        return user_val, user_unit, user_src, None, None, None, user_val, user_unit, user_src
    return None, None, None, None, None, None, None, None, None


def _compute_cohort_deal_metrics(
    prepared: list[dict[str, Any]],
) -> None:
    """Annotate prepared index dicts with cohort_median_inr, price_vs_market_pct, deal_badge, cohort_size."""
    exact_buckets: dict[tuple[str, str, str, int], list[int]] = {}
    model_year_buckets: dict[tuple[str, str, str], list[tuple[int, int]]] = {}

    for item in prepared:
        if item["availability"] == "sold":
            continue
        mk = (item["make_norm"] or "").strip().lower()
        md = (item["model_norm"] or "").strip().lower()
        fl = (item["fuel_norm"] or "").strip().lower()
        yr = item["year"]
        pr = item["price_inr"]
        if not (mk and md and fl and yr and pr and pr > 0):
            continue
        exact_buckets.setdefault((mk, md, fl, int(yr)), []).append(int(pr))
        model_year_buckets.setdefault((mk, md, fl), []).append((int(yr), int(pr)))

    for item in prepared:
        item["cohort_median_inr"] = None
        item["price_vs_market_pct"] = None
        item["deal_badge"] = None
        item["cohort_size"] = None
        if item["availability"] == "sold":
            continue
        mk = (item["make_norm"] or "").strip().lower()
        md = (item["model_norm"] or "").strip().lower()
        fl = (item["fuel_norm"] or "").strip().lower()
        yr = item["year"]
        pr = item["price_inr"]
        if not (mk and md and fl and yr and pr and pr > 0):
            continue

        yr_i = int(yr)
        prices = exact_buckets.get((mk, md, fl, yr_i), [])
        if len(prices) < 3:
            prices = [p for y, p in model_year_buckets.get((mk, md, fl), []) if abs(y - yr_i) <= 1]
        if len(prices) < 3:
            continue

        med = int(round(statistics.median(prices)))
        if med <= 0:
            continue
        pct_diff = round((int(pr) - med) / med * 100.0, 1)
        if pct_diff <= -60.0 or (int(pr) < 75_000 and med >= 250_000):
            # Extreme negative outliers (e.g., typo/token prices like ₹27,500) must not be promoted as Great Deals
            badge = None
        elif pct_diff <= -8.0:
            badge = "Great Deal"
        elif pct_diff <= 8.0:
            badge = "Fair Price"
        else:
            badge = "Above Market"

        item["cohort_median_inr"] = med
        item["price_vs_market_pct"] = pct_diff
        item["deal_badge"] = badge
        item["cohort_size"] = len(prices)


def _deduplicate_prepared(prepared: list[dict[str, Any]]) -> None:
    """Group listings sharing a canonical unmasked registration plate and pick one primary row per group."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in prepared:
        item["is_primary_dedup"] = 1
        item["duplicate_refs_json"] = "[]"
        groups.setdefault(item["dedup_group_id"], []).append(item)

    avail_rank = {"sellable": 0, "reserved": 1, "sold": 2}

    def _winner_key(x: dict[str, Any]) -> tuple[Any, ...]:
        return (
            avail_rank.get(x["availability"], 3),
            0 if x["dealer_type"] == "local" else 1,
            x["price_inr"] if x["price_inr"] and x["price_inr"] > 0 else 10**12,
            -(x.get("_detail_richness") or 0),
            x["source"],
            x["listing_id"],
        )

    for grp_items in groups.values():
        if len(grp_items) <= 1:
            continue
        grp_items.sort(key=_winner_key)
        primary = grp_items[0]
        alt_refs = [
            {
                "ref": f"{alt['source']}:{alt['listing_id']}",
                "source": alt["source"],
                "listing_id": alt["listing_id"],
                "price_inr": alt["price_inr"],
                "city": alt["city_norm"],
                "url": alt.get("_url") or "",
            }
            for alt in grp_items[1:]
        ]
        primary["is_primary_dedup"] = 1
        primary["duplicate_refs_json"] = json.dumps(alt_refs, ensure_ascii=False)
        for dup in grp_items[1:]:
            dup["is_primary_dedup"] = 0
            dup["duplicate_refs_json"] = "[]"


def _acquire_index_lock(conn: DbConnection) -> None:
    conn.execute("SELECT pg_advisory_lock(hashtext(current_schema() || '.car_search_index'))")


def _release_index_lock(conn: DbConnection) -> None:
    try:
        conn.execute("SELECT pg_advisory_unlock(hashtext(current_schema() || '.car_search_index'))")
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass


def rebuild_search_index(conn: DbConnection) -> int:
    """Rebuild PostgreSQL car_search_index (GIN tsvector + pg_trgm + dedup + dual efficiency + cohort deal score)."""
    _acquire_index_lock(conn)
    try:
        return _rebuild_search_index_locked(conn)
    finally:
        _release_index_lock(conn)


def _rebuild_search_index_locked(conn: DbConnection) -> int:
    conn.executescript(PG_SEARCH_INDEX_SCHEMA)
    has_listings = conn.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'listings'"
    ).fetchone()
    if not has_listings:
        conn.commit()
        return 0

    exact_ref, fallback_ref = _load_mileage_reference()

    rows = conn.execute(
        """
        SELECT source, listing_id, url, title, make, model, year, make_month_year, kms, fuel_type,
               transmission, body_type, owner_number, color, rto, registration_number, registration_type,
               location, price_inr, emi_inr, savings_inr, status, is_certified, description,
               features_json, specs_json, image_url, updated_at
        FROM listings
        WHERE is_active = 1
        """
    ).fetchall()

    prepared: list[dict[str, Any]] = []
    for r in rows:
        source = r["source"]
        listing_id = r["listing_id"]
        title = (r["title"] or "").strip()
        if not title and not r["make"] and not r["model"]:
            continue
        if is_non_car_vehicle(title, r["make"], r["body_type"]):
            continue
        dealer_type = "aggregator" if source in AGGREGATOR_SOURCES else "local"
        canonical_reg = normalize_registration_number(r["registration_number"])

        make_norm = normalize_make(r["make"], title=title)
        model_norm = normalize_model(make_norm, r["model"], title)
        city_norm, metro_norm, rto_state = normalize_location(r["location"], r["rto"], source=source)
        availability = normalize_availability(r["status"])
        year_val = r["year"] or parse_year_from_text(r["make_month_year"]) or parse_year_from_text(title)
        price_inr = r["price_inr"]

        mk_key = (make_norm or "").strip().lower()
        md_key = (model_norm or "").strip().lower()
        if canonical_reg:
            dedup_group_id = f"reg:{canonical_reg}:{mk_key}:{md_key}"
        elif mk_key and md_key and year_val and r["kms"] and r["kms"] > 0 and price_inr and price_inr > 0:
            dedup_group_id = f"spec:{mk_key}:{md_key}:{year_val}:{r['kms']}:{price_inr}:{city_norm or ''}"
        else:
            dedup_group_id = f"{source}:{listing_id}"
        model_compact = re.sub(r"[\s-]+", "", (model_norm or "").lower())
        title_compact = re.sub(r"[\s-]+", "", title.lower())
        fuel_norm, is_cng, is_hybrid = normalize_fuel(
            r["fuel_type"], title, specs_json=r["specs_json"], description=r["description"]
        )
        trans_norm, gearbox_detail = normalize_transmission(
            r["transmission"], title=title, make_norm=make_norm, fuel_norm=fuel_norm
        )
        body_norm = normalize_body_type(r["body_type"], model_norm, title)
        color_norm = normalize_color(r["color"])
        is_unregistered = normalize_is_unregistered(
            r["rto"], r["registration_number"], r["registration_type"], title
        )

        emi_est = r["emi_inr"]
        if price_inr and price_inr > 0:
            std_emi = estimate_monthly_emi(price_inr)
            min_plausible_emi = max(500, int(std_emi * 0.65))
            max_plausible_emi = max(2500, int(std_emi * 1.45))
            if emi_est is None or emi_est < min_plausible_emi or emi_est > max_plausible_emi:
                emi_est = std_emi
        elif emi_est is not None and emi_est <= 0:
            emi_est = None

        savings_inr = r["savings_inr"] or 0
        has_price_drop = 1 if savings_inr > 0 else 0
        (
            eff_val, eff_unit, eff_src,
            arai_val, arai_unit, arai_src,
            user_val, user_unit, user_src,
        ) = _resolve_dual_efficiency(
            r["specs_json"], make_norm, model_norm, fuel_norm, trans_norm, exact_ref, fallback_ref
        )

        specs_text = _flatten_json_text(r["specs_json"])
        seating_tags = _seating_search_tags(title, model_norm, specs_text)
        seating_capacity = normalize_seating_capacity(title, model_norm, specs_text)
        search_doc = " ".join(
            p
            for p in (
                title,
                make_norm or "",
                model_norm or "",
                body_norm or "",
                fuel_norm or "",
                trans_norm or "",
                r["color"] or "",
                color_norm or "",
                "unregistered" if is_unregistered else "",
                city_norm or "",
                metro_norm or "",
                r["rto"] or "",
                canonical_reg or "",
                DEALER_SEARCH_NAMES.get(source, source),
                seating_tags,
                r["description"] or "",
                _flatten_json_text(r["features_json"]),
                specs_text,
            )
            if p
        )
        richness = (
            (1 if r["image_url"] else 0)
            + (1 if r["specs_json"] and r["specs_json"] != "{}" else 0)
            + (1 if r["features_json"] and r["features_json"] != "{}" else 0)
            + (1 if r["description"] else 0)
        )

        prepared.append(
            {
                "source": source,
                "listing_id": listing_id,
                "dealer_type": dealer_type,
                "canonical_reg_no": canonical_reg,
                "dedup_group_id": dedup_group_id,
                "make_norm": make_norm,
                "model_norm": model_norm,
                "model_compact": model_compact,
                "title_compact": title_compact,
                "fuel_norm": fuel_norm,
                "is_cng": is_cng,
                "is_hybrid": is_hybrid,
                "trans_norm": trans_norm,
                "gearbox_detail": gearbox_detail,
                "body_norm": body_norm,
                "city_norm": city_norm,
                "metro_norm": metro_norm,
                "rto_state": rto_state,
                "availability": availability,
                "price_inr": price_inr,
                "emi_est": emi_est,
                "savings_inr": savings_inr,
                "has_price_drop": has_price_drop,
                "year": year_val,
                "kms": r["kms"],
                "owner_number": r["owner_number"],
                "is_certified": 1 if r["is_certified"] else 0,
                "color_norm": color_norm,
                "is_unregistered": is_unregistered,
                "seating_capacity": seating_capacity,
                "eff_val": eff_val,
                "eff_unit": eff_unit,
                "eff_src": eff_src,
                "arai_val": arai_val,
                "arai_unit": arai_unit,
                "arai_src": arai_src,
                "user_val": user_val,
                "user_unit": user_unit,
                "user_src": user_src,
                "updated_at": r["updated_at"] or "",
                "search_doc": search_doc,
                "_detail_richness": richness,
                "_url": r["url"] or "",
            }
        )

    _deduplicate_prepared(prepared)
    primary_items = [p for p in prepared if p["is_primary_dedup"] == 1]
    _compute_cohort_deal_metrics(primary_items)
    for p in prepared:
        if p["is_primary_dedup"] != 1:
            p.setdefault("cohort_median_inr", None)
            p.setdefault("price_vs_market_pct", None)
            p.setdefault("deal_badge", None)
            p.setdefault("cohort_size", None)

    conn.commit()
    with conn._raw.cursor() as cur:
        cur.execute("SET LOCAL synchronous_commit = off")
        cur.execute(
            """
            CREATE TEMP TABLE _csi_stage (
                source TEXT NOT NULL,
                listing_id TEXT NOT NULL,
                dealer_type TEXT NOT NULL,
                canonical_reg_no TEXT,
                dedup_group_id TEXT,
                is_primary_dedup INTEGER NOT NULL,
                duplicate_refs_json TEXT NOT NULL,
                make_norm TEXT,
                model_norm TEXT,
                model_compact TEXT NOT NULL,
                title_compact TEXT NOT NULL,
                fuel_norm TEXT,
                is_cng INTEGER NOT NULL,
                is_hybrid INTEGER NOT NULL,
                transmission_norm TEXT,
                gearbox_detail TEXT,
                body_type_norm TEXT,
                city_norm TEXT,
                metro_norm TEXT,
                rto_state TEXT,
                availability TEXT NOT NULL,
                price_inr BIGINT,
                emi_est_inr INTEGER,
                savings_inr BIGINT,
                has_price_drop INTEGER NOT NULL,
                year INTEGER,
                kms INTEGER,
                owner_number INTEGER,
                is_certified INTEGER NOT NULL,
                color_norm TEXT,
                is_unregistered INTEGER NOT NULL,
                seating_capacity INTEGER,
                efficiency_value DOUBLE PRECISION,
                efficiency_unit TEXT,
                efficiency_source TEXT,
                arai_efficiency_value DOUBLE PRECISION,
                arai_efficiency_unit TEXT,
                arai_efficiency_source TEXT,
                user_efficiency_value DOUBLE PRECISION,
                user_efficiency_unit TEXT,
                user_efficiency_source TEXT,
                cohort_median_inr BIGINT,
                price_vs_market_pct DOUBLE PRECISION,
                deal_badge TEXT,
                cohort_size INTEGER,
                search_doc TEXT NOT NULL,
                updated_at TEXT NOT NULL
            ) ON COMMIT DROP
            """
        )
        with cur.copy(
            """
            COPY _csi_stage (
                source, listing_id, dealer_type,
                canonical_reg_no, dedup_group_id, is_primary_dedup, duplicate_refs_json,
                make_norm, model_norm,
                model_compact, title_compact,
                fuel_norm, is_cng, is_hybrid, transmission_norm, gearbox_detail,
                body_type_norm, city_norm, metro_norm, rto_state, availability,
                price_inr, emi_est_inr, savings_inr, has_price_drop,
                year, kms, owner_number, is_certified,
                color_norm, is_unregistered, seating_capacity,
                efficiency_value, efficiency_unit, efficiency_source,
                arai_efficiency_value, arai_efficiency_unit, arai_efficiency_source,
                user_efficiency_value, user_efficiency_unit, user_efficiency_source,
                cohort_median_inr, price_vs_market_pct, deal_badge, cohort_size,
                search_doc, updated_at
            ) FROM STDIN
            """
        ) as copy:
            for p in prepared:
                copy.write_row(
                    (
                        p["source"], p["listing_id"], p["dealer_type"],
                        p["canonical_reg_no"], p["dedup_group_id"], p["is_primary_dedup"], p["duplicate_refs_json"],
                        p["make_norm"], p["model_norm"],
                        p["model_compact"], p["title_compact"], p["fuel_norm"], p["is_cng"], p["is_hybrid"],
                        p["trans_norm"], p["gearbox_detail"], p["body_norm"], p["city_norm"], p["metro_norm"],
                        p["rto_state"], p["availability"], p["price_inr"], p["emi_est"], p["savings_inr"],
                        p["has_price_drop"], p["year"], p["kms"], p["owner_number"], p["is_certified"],
                        p["color_norm"], p["is_unregistered"], p["seating_capacity"],
                        p["eff_val"], p["eff_unit"], p["eff_src"],
                        p["arai_val"], p["arai_unit"], p["arai_src"],
                        p["user_val"], p["user_unit"], p["user_src"],
                        p["cohort_median_inr"], p["price_vs_market_pct"], p["deal_badge"], p["cohort_size"],
                        p["search_doc"], p["updated_at"],
                    )
                )
                p.clear()

        total_indexed = len(prepared)
        prepared.clear()
        cur.execute("TRUNCATE TABLE car_search_index")
        cur.execute(
            """
            INSERT INTO car_search_index (
                source, listing_id, dealer_type,
                canonical_reg_no, dedup_group_id, is_primary_dedup, duplicate_refs_json,
                make_norm, model_norm,
                model_compact, title_compact,
                fuel_norm, is_cng, is_hybrid, transmission_norm, gearbox_detail,
                body_type_norm, city_norm, metro_norm, rto_state, availability,
                price_inr, emi_est_inr, savings_inr, has_price_drop,
                year, kms, owner_number, is_certified,
                color_norm, is_unregistered, seating_capacity,
                efficiency_value, efficiency_unit, efficiency_source,
                arai_efficiency_value, arai_efficiency_unit, arai_efficiency_source,
                user_efficiency_value, user_efficiency_unit, user_efficiency_source,
                cohort_median_inr, price_vs_market_pct, deal_badge, cohort_size,
                search_tsv, updated_at
            )
            SELECT
                source, listing_id, dealer_type,
                canonical_reg_no, dedup_group_id, is_primary_dedup, duplicate_refs_json,
                make_norm, model_norm,
                model_compact, title_compact,
                fuel_norm, is_cng, is_hybrid, transmission_norm, gearbox_detail,
                body_type_norm, city_norm, metro_norm, rto_state, availability,
                price_inr, emi_est_inr, savings_inr, has_price_drop,
                year, kms, owner_number, is_certified,
                color_norm, is_unregistered, seating_capacity,
                efficiency_value, efficiency_unit, efficiency_source,
                arai_efficiency_value, arai_efficiency_unit, arai_efficiency_source,
                user_efficiency_value, user_efficiency_unit, user_efficiency_source,
                cohort_median_inr, price_vs_market_pct, deal_badge, cohort_size,
                to_tsvector('simple', search_doc), updated_at
            FROM _csi_stage
            """
        )
    conn.commit()
    try:
        conn.execute("ANALYZE car_search_index")
        conn.commit()
    except Exception:
        conn.rollback()
    return total_indexed


def ensure_search_index(conn: DbConnection, *, force_count_check: bool = True) -> int:
    """Build the search index if missing or schema-outdated."""
    has_table = conn.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'car_search_index'"
    ).fetchone()
    if has_table:
        cols = {
            r[0]
            for r in conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'car_search_index'"
            ).fetchall()
        }
        if {"deal_badge", "user_efficiency_value", "is_primary_dedup", "color_norm", "is_unregistered", "seating_capacity"}.issubset(cols):
            if not force_count_check:
                has_row = conn.execute("SELECT 1 FROM car_search_index LIMIT 1").fetchone()
                if has_row is not None:
                    return 1
            else:
                idx_count = conn.execute("SELECT COUNT(*) FROM car_search_index").fetchone()[0]
                if idx_count > 0:
                    return idx_count

    _acquire_index_lock(conn)
    try:
        has_table = conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'car_search_index'"
        ).fetchone()
        if not has_table:
            return _rebuild_search_index_locked(conn)
        cols = {
            r[0]
            for r in conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'car_search_index'"
            ).fetchall()
        }
        if not {"deal_badge", "user_efficiency_value", "is_primary_dedup", "color_norm", "is_unregistered", "seating_capacity"}.issubset(cols):
            conn.execute("DROP TABLE IF EXISTS car_search_index")
            return _rebuild_search_index_locked(conn)
        idx_count = conn.execute("SELECT COUNT(*) FROM car_search_index").fetchone()[0]
        if idx_count == 0:
            has_listings = conn.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'listings'"
            ).fetchone()
            if has_listings:
                active_count = conn.execute("SELECT COUNT(*) FROM listings WHERE is_active = 1").fetchone()[0]
                if active_count > 0:
                    return _rebuild_search_index_locked(conn)
        return idx_count
    finally:
        _release_index_lock(conn)
