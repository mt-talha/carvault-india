"""Deterministic PostgreSQL + tsvector full-text search, comparison, similarity, and constraint relaxation."""

from __future__ import annotations

import difflib
import json
import re
from typing import Any

from pydantic import BaseModel, Field

from backend.db import DbConnection
from backend.finance import estimate_monthly_emi
from backend.search_index import (
    AGGREGATOR_SOURCES,
    CITY_SYNONYMS,
    STATE_TO_RTO,
    STATE_TO_RTO_MULTI,
    ensure_search_index,
    normalize_availability,
    normalize_color,
    normalize_make,
)
from backend.taxonomy import DARK_COLORS, METRO_ALIASES

_SOURCE_TO_CODE: dict[str, str] = {
    "spinny": "hub-01",
    "cars24": "hub-02",
    "carwale": "hub-03",
    "autolounge": "loc-01",
    "carstreet": "loc-02",
    "luxuryride": "loc-03",
    "jollymotors": "loc-04",
    "bigboytoyz": "loc-05",
    "autobest": "loc-06",
    "bestmotors": "loc-07",
    "navinmotors": "loc-08",
    "kamdhenucars": "loc-09",
    "luxurymotorz": "loc-10",
    "luxemoto": "loc-11",
    "carmax": "loc-12",
    "rkmotors": "loc-13",
    "hariramcars": "loc-14",
    "cherishcars": "loc-15",
    "elitecarz": "loc-16",
    "newfairdealcarbazar": "loc-17",
    "mycar": "loc-18",
    "ascars": "loc-19",
    "harmanmotors": "loc-20",
}
_CODE_TO_SOURCE: dict[str, str] = {v: k for k, v in _SOURCE_TO_CODE.items()}

def encode_source(source: str) -> str:
    return source


def decode_source(source_or_code: str) -> str:
    return _CODE_TO_SOURCE.get(source_or_code, source_or_code)


def encode_ref(ref: str) -> str:
    return ref


def decode_ref(ref: str) -> str:
    if ":" not in ref:
        return ref
    src, lid = ref.split(":", 1)
    return f"{decode_source(src)}:{lid}"


def _normalize_rto_states(vals: list[str]) -> list[str]:
    out: list[str] = []
    for val in vals:
        cleaned = val.strip().lower()
        if not cleaned:
            continue
        if cleaned in STATE_TO_RTO_MULTI:
            out.extend(STATE_TO_RTO_MULTI[cleaned])
        elif cleaned in STATE_TO_RTO:
            out.append(STATE_TO_RTO[cleaned])
        else:
            matched = False
            for state_name in sorted(STATE_TO_RTO.keys(), key=len, reverse=True):
                if state_name in cleaned:
                    if state_name in STATE_TO_RTO_MULTI:
                        out.extend(STATE_TO_RTO_MULTI[state_name])
                    else:
                        out.append(STATE_TO_RTO[state_name])
                    matched = True
                    break
            if not matched:
                out.append(val.strip().upper()[:2])
    return list(dict.fromkeys(out))


def _normalize_rto_state(val: str) -> str:
    codes = _normalize_rto_states([val])
    return codes[0] if codes else val.strip().upper()[:2]


def _sanitize_text(raw: str | None) -> str | None:
    return raw


def _sanitize_location(loc: str | None, city: str | None) -> str | None:
    if loc and loc.strip():
        return loc.strip()
    return city.title() if city else None


class SearchFilters(BaseModel):
    makes: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)
    body_types: list[str] = Field(default_factory=list)
    fuels: list[str] = Field(default_factory=list)
    transmissions: list[str] = Field(default_factory=list)
    min_price_inr: int | None = None
    max_price_inr: int | None = None
    max_emi_inr: int | None = None
    min_year: int | None = None
    max_year: int | None = None
    max_kms: int | None = None
    max_owners: int | None = None
    min_efficiency: float | None = None
    min_user_efficiency: float | None = None
    colors: list[str] = Field(default_factory=list)
    unregistered_only: bool = False
    seven_seater_only: bool = False
    cities: list[str] = Field(default_factory=list)
    metros: list[str] = Field(default_factory=list)
    dealer_types: list[str] = Field(default_factory=list)  # ['local'] or ['aggregator']
    sources: list[str] = Field(default_factory=list)
    rto_states: list[str] = Field(default_factory=list)
    has_price_drop_only: bool = False
    great_deals_only: bool = False
    certified_only: bool = False
    include_reserved: bool = True
    include_sold: bool = False
    include_unpriced: bool = False
    include_duplicates: bool = False
    text_query: str | None = None
    sort_by: str = "relevance"  # relevance | price_asc | price_desc | emi_desc | kms_asc | year_desc | savings_desc | efficiency_desc | user_efficiency_desc | deal_desc


def merge_filters(current: SearchFilters, patch: dict[str, Any], reset: bool = False) -> SearchFilters:
    """Apply a sparse filter patch onto the current session SearchFilters."""
    base = SearchFilters() if reset else current.model_copy(deep=True)
    data = base.model_dump()
    for key, val in patch.items():
        if key not in data:
            continue
        if val is None and isinstance(data[key], list):
            data[key] = []
        elif val is None and isinstance(data[key], bool):
            data[key] = False
        else:
            data[key] = val
    # Auto-clear stale carried-over lower/upper bounds when the user switches direction
    if "max_price_inr" in patch and "min_price_inr" not in patch:
        if data.get("min_price_inr") is not None and data.get("max_price_inr") is not None and data["min_price_inr"] > data["max_price_inr"]:
            data["min_price_inr"] = None
    if "min_price_inr" in patch and "max_price_inr" not in patch:
        if data.get("min_price_inr") is not None and data.get("max_price_inr") is not None and data["min_price_inr"] > data["max_price_inr"]:
            data["max_price_inr"] = None
    if "max_year" in patch and "min_year" not in patch:
        if data.get("min_year") is not None and data.get("max_year") is not None and data["min_year"] > data["max_year"]:
            data["min_year"] = None
    if "min_year" in patch and "max_year" not in patch:
        if data.get("min_year") is not None and data.get("max_year") is not None and data["min_year"] > data["max_year"]:
            data["max_year"] = None
    return SearchFilters.model_validate(data)


def _to_pg_tsquery(raw: str | None) -> str | None:
    if not raw:
        return None
    tokens = re.findall(r"[A-Za-z0-9]+", raw.strip())
    if not tokens:
        return None
    return " & ".join(f"{t.lower()}:*" for t in tokens[:8])


_FUZZY_VOCAB_CACHE: dict[str, list[str]] = {}


def _get_fuzzy_vocab(conn: DbConnection) -> list[str]:
    meta = conn.execute(
        "SELECT current_schema(), MAX(updated_at), COUNT(*) FROM car_search_index"
    ).fetchone()
    cache_key = f"{meta[0]}|{meta[1]}|{meta[2]}" if meta else "default|None|0"
    cached = _FUZZY_VOCAB_CACHE.get(cache_key)
    if cached is not None:
        return cached
    vocab: set[str] = set()
    rows = conn.execute(
        "SELECT DISTINCT LOWER(make_norm) AS mk, LOWER(model_norm) AS md FROM car_search_index WHERE make_norm IS NOT NULL OR model_norm IS NOT NULL"
    ).fetchall()
    for r in rows:
        for part in (r["mk"], r["md"]):
            if part:
                for w in re.findall(r"[a-z0-9]+", part):
                    if len(w) >= 3:
                        vocab.add(w)
    vocab_list = list(vocab)
    if len(_FUZZY_VOCAB_CACHE) > 8:
        _FUZZY_VOCAB_CACHE.clear()
    _FUZZY_VOCAB_CACHE[cache_key] = vocab_list
    return vocab_list


def _build_fuzzy_tsquery(conn: DbConnection, raw: str) -> str | None:
    tokens = re.findall(r"[A-Za-z0-9]+", raw.strip())
    if not tokens:
        return None
    vocab_list = _get_fuzzy_vocab(conn)
    if not vocab_list:
        return None
    toks = [t.lower() for t in tokens[:8]]
    hit_rows = conn.execute(
        "SELECT t, EXISTS(SELECT 1 FROM car_search_index WHERE search_tsv @@ to_tsquery('simple', t || ':*') LIMIT 1) AS hit FROM unnest(?::text[]) AS t",
        (toks,),
    ).fetchall()
    hits = {r["t"]: bool(r["hit"]) for r in hit_rows}
    parts_q: list[str] = []
    changed = False
    for low in toks:
        if hits.get(low):
            parts_q.append(f"{low}:*")
            continue
        if len(low) >= 4:
            close = difflib.get_close_matches(low, vocab_list, n=2, cutoff=0.72)
            if close:
                changed = True
                if len(close) == 1:
                    parts_q.append(f"{close[0]}:*")
                else:
                    parts_q.append("(" + " | ".join(f"{c}:*" for c in close) + ")")
                continue
        parts_q.append(f"{low}:*")
    return " & ".join(parts_q) if changed else None


def _resolve_tsquery(conn: DbConnection, text_query: str | None) -> str | None:
    """Resolve user keywords into a PostgreSQL tsquery string, falling back to fuzzy make/model matching."""
    ts_q = _to_pg_tsquery(text_query)
    if not ts_q:
        return None
    exact = conn.execute(
        "SELECT 1 FROM car_search_index WHERE search_tsv @@ to_tsquery('simple', ?) LIMIT 1",
        (ts_q,),
    ).fetchone()
    if exact:
        return ts_q
    if text_query:
        fuzzy_q = _build_fuzzy_tsquery(conn, text_query)
        if fuzzy_q:
            return fuzzy_q
    return ts_q


def _normalize_city_filters(cities: list[str]) -> tuple[list[str], list[str]]:
    canon_cities: list[str] = []
    extra_metros: list[str] = []
    for c in cities:
        low = " ".join(c.strip().lower().split())
        if not low:
            continue
        if low in ("delhi ncr", "delhi-ncr", "ncr"):
            extra_metros.append("delhi-ncr")
        elif low in ("mumbai mmr", "mumbai-mmr", "mmr"):
            extra_metros.append("mumbai-mmr")
        elif low in ("chandigarh tricity", "chandigarh-tricity", "tricity"):
            extra_metros.append("chandigarh-tricity")
        else:
            canon_cities.append(CITY_SYNONYMS.get(low, low))
    return canon_cities, extra_metros


def _normalize_metro_filters(metros: list[str]) -> list[str]:
    out: list[str] = []
    for m in metros:
        low = " ".join(m.strip().lower().split())
        if not low:
            continue
        canon = METRO_ALIASES.get(low)
        if not canon:
            city_canon = CITY_SYNONYMS.get(low, low)
            canon = METRO_ALIASES.get(city_canon, low.replace(" ", "-"))
        out.append(canon)
    return list(dict.fromkeys(out))


def _build_where_clause(filters: SearchFilters, resolved_tsq: str | None = None) -> tuple[str, list[Any], bool]:
    clauses: list[str] = []
    params: list[Any] = []
    uses_fts = False

    avails = ["'sellable'"]
    if filters.include_reserved:
        avails.append("'reserved'")
    if filters.include_sold:
        avails.append("'sold'")
    clauses.append(f"c.availability IN ({', '.join(avails)})")

    if filters.makes:
        normed = [normalize_make(m) or m for m in filters.makes if m.strip()]
        if normed:
            ph = ", ".join("?" for _ in normed)
            clauses.append(f"LOWER(c.make_norm) IN ({ph})")
            params.extend(m.lower() for m in normed)

    if filters.models:
        sub = []
        for mod in filters.models:
            m = mod.strip().lower()
            m_compact = re.sub(r"[\s-]+", "", m)
            if m:
                if len(m_compact) < 3:
                    sub.append("(LOWER(c.model_norm) = ? OR c.model_compact = ?)")
                    params.extend([m, m_compact])
                elif m == "swift":
                    sub.append(
                        "((LOWER(c.model_norm) = ? OR c.model_compact = ?) OR (c.model_compact LIKE ? AND LOWER(c.model_norm) NOT LIKE '%dzire%'))"
                    )
                    params.extend([m, m_compact, f"%{m_compact}%"])
                else:
                    sub.append(
                        "(LOWER(c.model_norm) LIKE ? OR c.model_compact LIKE ? OR c.title_compact LIKE ?)"
                    )
                    params.extend([f"%{m}%", f"%{m_compact}%", f"%{m_compact}%"])
        if sub:
            clauses.append("(" + " OR ".join(sub) + ")")

    if filters.body_types:
        bts = [b.strip().lower() for b in filters.body_types if b.strip()]
        if bts:
            ph = ", ".join("?" for _ in bts)
            clauses.append(f"LOWER(c.body_type_norm) IN ({ph})")
            params.extend(bts)

    if filters.fuels:
        fuel_sub = []
        for f in filters.fuels:
            fl = f.strip().lower()
            if fl == "cng":
                fuel_sub.append("(c.fuel_norm = 'cng' OR c.is_cng = 1)")
            elif fl == "hybrid":
                fuel_sub.append("(c.fuel_norm = 'hybrid' OR c.is_hybrid = 1)")
            elif fl:
                fuel_sub.append("c.fuel_norm = ?")
                params.append(fl)
        if fuel_sub:
            clauses.append("(" + " OR ".join(fuel_sub) + ")")

    if filters.transmissions:
        trs = [t.strip().lower() for t in filters.transmissions if t.strip()]
        if trs:
            ph = ", ".join("?" for _ in trs)
            clauses.append(f"LOWER(c.transmission_norm) IN ({ph})")
            params.extend(trs)

    if filters.min_price_inr is not None:
        clauses.append("c.price_inr IS NOT NULL AND c.price_inr >= ?")
        params.append(filters.min_price_inr)

    if filters.max_price_inr is not None:
        if filters.include_unpriced:
            clauses.append("(c.price_inr IS NULL OR c.price_inr <= ?)")
        else:
            clauses.append("c.price_inr IS NOT NULL AND c.price_inr > 0 AND c.price_inr <= ?")
        params.append(filters.max_price_inr)

    if filters.max_emi_inr is not None:
        clauses.append("c.emi_est_inr IS NOT NULL AND c.emi_est_inr > 0 AND c.emi_est_inr <= ?")
        params.append(filters.max_emi_inr)

    if filters.min_year is not None:
        clauses.append("c.year IS NOT NULL AND c.year >= ?")
        params.append(filters.min_year)

    if filters.max_year is not None:
        clauses.append("c.year IS NOT NULL AND c.year <= ?")
        params.append(filters.max_year)

    if filters.max_kms is not None:
        clauses.append("c.kms IS NOT NULL AND c.kms <= ?")
        params.append(filters.max_kms)

    if filters.max_owners is not None:
        clauses.append("c.owner_number IS NOT NULL AND c.owner_number <= ?")
        params.append(filters.max_owners)

    if not filters.include_duplicates:
        clauses.append("c.is_primary_dedup = 1")

    if filters.min_efficiency is not None:
        wants_electric = "electric" in [f.strip().lower() for f in filters.fuels]
        if wants_electric or filters.min_efficiency >= 50:
            clauses.append("c.efficiency_value IS NOT NULL AND c.efficiency_value >= ?")
        else:
            clauses.append(
                "c.efficiency_value IS NOT NULL AND (c.efficiency_unit IS NULL OR c.efficiency_unit != 'km_range') AND c.efficiency_value >= ?"
            )
        params.append(filters.min_efficiency)

    if filters.min_user_efficiency is not None:
        clauses.append(
            "c.user_efficiency_value IS NOT NULL AND (c.user_efficiency_unit IS NULL OR c.user_efficiency_unit != 'km_range') AND c.user_efficiency_value >= ?"
        )
        params.append(filters.min_user_efficiency)

    if filters.colors:
        color_vals: list[str] = []
        for col in filters.colors:
            cl = col.strip().lower()
            if not cl:
                continue
            if cl in ("dark", "dark colors", "dark colours"):
                color_vals.extend(sorted(DARK_COLORS))
            else:
                norm_c = normalize_color(cl) or cl
                color_vals.append(norm_c)
        color_vals = list(dict.fromkeys(color_vals))
        if color_vals:
            ph = ", ".join("?" for _ in color_vals)
            clauses.append(f"c.color_norm IN ({ph})")
            params.extend(color_vals)

    if filters.unregistered_only:
        clauses.append("c.is_unregistered = 1")

    if filters.seven_seater_only:
        clauses.append("c.seating_capacity IS NOT NULL AND c.seating_capacity >= 7")

    canon_cities, extra_metros = _normalize_city_filters(filters.cities)
    all_metros = _normalize_metro_filters([*filters.metros, *extra_metros])
    if canon_cities or all_metros:
        loc_sub = []
        if canon_cities:
            ph = ", ".join("?" for _ in canon_cities)
            loc_sub.append(f"c.city_norm IN ({ph})")
            params.extend(canon_cities)
        if all_metros:
            ph = ", ".join("?" for _ in all_metros)
            loc_sub.append(f"c.metro_norm IN ({ph})")
            params.extend(all_metros)
        clauses.append("(" + " OR ".join(loc_sub) + ")")

    if filters.dealer_types:
        dts: list[str] = []
        for d in filters.dealer_types:
            dl = d.strip().lower()
            if not dl:
                continue
            if "local" in dl or "independent" in dl or "showroom" in dl:
                dts.append("local")
            elif "agg" in dl or "spinny" in dl or "cars24" in dl or "carwale" in dl or "national" in dl or "hub" in dl:
                dts.append("aggregator")
            else:
                dts.append(dl)
        dts = list(dict.fromkeys(dts))
        if dts:
            ph = ", ".join("?" for _ in dts)
            clauses.append(f"c.dealer_type IN ({ph})")
            params.extend(dts)

    if filters.sources:
        srcs = [decode_source(s.strip().lower()) for s in filters.sources if s.strip()]
        if srcs:
            ph = ", ".join("?" for _ in srcs)
            clauses.append(f"c.source IN ({ph})")
            params.extend(srcs)

    if filters.rto_states:
        rst = _normalize_rto_states([r for r in filters.rto_states if r.strip()])
        if rst:
            ph = ", ".join("?" for _ in rst)
            clauses.append(f"c.rto_state IN ({ph})")
            params.extend(rst)

    if filters.has_price_drop_only:
        clauses.append("c.has_price_drop = 1")

    if filters.great_deals_only:
        clauses.append("c.deal_badge = 'Great Deal'")

    if filters.certified_only:
        clauses.append("c.is_certified = 1")

    ts_q = resolved_tsq if resolved_tsq is not None else _to_pg_tsquery(filters.text_query)
    if ts_q:
        clauses.append("c.search_tsv @@ to_tsquery('simple', ?)")
        params.append(ts_q)
        uses_fts = True

    return " AND ".join(clauses), params, uses_fts


def _row_to_card(r: Any) -> dict[str, Any]:
    keys = set(r.keys())
    pub_source = r["source"]
    dealer_type = (
        r["idx_dealer_type"]
        if "idx_dealer_type" in keys and r["idx_dealer_type"] is not None
        else (r["dealer_type"] if "dealer_type" in keys and r["dealer_type"] is not None else ("aggregator" if pub_source in AGGREGATOR_SOURCES else "local"))
    )
    availability = (
        r["idx_availability"]
        if "idx_availability" in keys and r["idx_availability"] is not None
        else (r["availability"] if "availability" in keys and r["availability"] is not None else normalize_availability(r["status"]))
    )
    price_inr = r["price_inr"]
    emi_est = r["emi_est_inr"] if "emi_est_inr" in keys else None
    if (emi_est is None or emi_est <= 0) and price_inr and price_inr > 0:
        emi_est = estimate_monthly_emi(price_inr)
    city_val = r["city_norm"] if "city_norm" in keys else None
    raw_dups = r["duplicate_refs_json"] if "duplicate_refs_json" in keys else None
    try:
        also_listed_on = json.loads(raw_dups) if raw_dups else []
    except Exception:
        also_listed_on = []
    return {
        "ref": f"{pub_source}:{r['listing_id']}",
        "source": pub_source,
        "listing_id": r["listing_id"],
        "dealer_type": dealer_type,
        "url": r["url"] or "",
        "title": r["title"],
        "make": r["make_norm"] or r["make"],
        "model": r["model_norm"] or r["model"],
        "body_type": r["body_type_norm"] or r["body_type"],
        "fuel_type": r["fuel_norm"] or r["fuel_type"],
        "transmission": r["transmission_norm"] or r["transmission"],
        "gearbox_detail": r["gearbox_detail"],
        "year": r["year"],
        "kms": r["kms"],
        "owner_number": r["owner_number"],
        "ownership": r["ownership"],
        "color": r["color"],
        "rto": r["rto"],
        "canonical_reg_no": r["canonical_reg_no"] if "canonical_reg_no" in keys else None,
        "also_listed_on": also_listed_on if isinstance(also_listed_on, list) else [],
        "city": city_val,
        "metro": r["metro_norm"] if "metro_norm" in keys else None,
        "location": _sanitize_location(r["location"], city_val),
        "price_inr": price_inr,
        "price_raw": r["price_raw"],
        "market_price_inr": r["market_price_inr"],
        "savings_inr": r["savings_inr"],
        "emi_est_inr": emi_est,
        "status": r["status"],
        "availability": availability,
        "is_certified": bool(r["is_certified"]),
        "efficiency_value": r["efficiency_value"],
        "efficiency_unit": r["efficiency_unit"],
        "efficiency_source": r["efficiency_source"],
        "arai_efficiency_value": r["arai_efficiency_value"] if "arai_efficiency_value" in keys else r["efficiency_value"],
        "arai_efficiency_unit": r["arai_efficiency_unit"] if "arai_efficiency_unit" in keys else r["efficiency_unit"],
        "arai_efficiency_source": r["arai_efficiency_source"] if "arai_efficiency_source" in keys else r["efficiency_source"],
        "user_efficiency_value": r["user_efficiency_value"] if "user_efficiency_value" in keys else None,
        "user_efficiency_unit": r["user_efficiency_unit"] if "user_efficiency_unit" in keys else None,
        "user_efficiency_source": r["user_efficiency_source"] if "user_efficiency_source" in keys else None,
        "cohort_median_inr": r["cohort_median_inr"] if "cohort_median_inr" in keys else None,
        "price_vs_market_pct": r["price_vs_market_pct"] if "price_vs_market_pct" in keys else None,
        "deal_badge": r["deal_badge"] if "deal_badge" in keys else None,
        "cohort_size": r["cohort_size"] if "cohort_size" in keys else None,
        "image_url": r["image_url"],
    }


def _order_by(sort_by: str, resolved_tsq: str | None, fuels: list[str] | None = None) -> tuple[str, list[Any]]:
    if sort_by == "price_asc":
        return "CASE WHEN c.price_inr IS NULL OR c.price_inr <= 0 THEN 1 ELSE 0 END, c.price_inr ASC, c.year DESC", []
    if sort_by == "price_desc":
        return "CASE WHEN c.price_inr IS NULL OR c.price_inr <= 0 THEN 1 ELSE 0 END, c.price_inr DESC, c.year DESC, c.kms ASC", []
    if sort_by == "emi_desc":
        return "CASE WHEN c.emi_est_inr IS NULL OR c.emi_est_inr <= 0 THEN 1 ELSE 0 END, c.emi_est_inr DESC, c.year DESC, c.kms ASC", []
    if sort_by == "kms_asc":
        return "CASE WHEN c.kms IS NULL THEN 1 ELSE 0 END, c.kms ASC, c.year DESC", []
    if sort_by == "year_desc":
        return "CASE WHEN c.year IS NULL THEN 1 ELSE 0 END, c.year DESC, c.kms ASC", []
    if sort_by == "savings_desc":
        return "c.savings_inr DESC, CASE WHEN c.price_inr IS NULL THEN 1 ELSE 0 END, c.price_inr ASC", []
    if sort_by == "deal_desc":
        return (
            "CASE WHEN c.price_vs_market_pct IS NULL THEN 1 ELSE 0 END, "
            "c.price_vs_market_pct ASC, "
            "CASE WHEN c.deal_badge = 'Great Deal' THEN 0 WHEN c.deal_badge = 'Fair Price' THEN 1 ELSE 2 END, "
            "c.savings_inr DESC, c.year DESC",
            [],
        )
    if sort_by == "user_efficiency_desc":
        return (
            "CASE WHEN c.user_efficiency_value IS NULL THEN 2 "
            "WHEN c.user_efficiency_unit = 'km_range' THEN 1 ELSE 0 END, "
            "c.user_efficiency_value DESC, c.year DESC",
            [],
        )
    if sort_by == "efficiency_desc":
        wants_electric = any(f.strip().lower() == "electric" for f in (fuels or []))
        if wants_electric:
            return "CASE WHEN c.efficiency_value IS NULL THEN 1 ELSE 0 END, c.efficiency_value DESC, c.year DESC", []
        return (
            "CASE WHEN c.efficiency_value IS NULL THEN 2 "
            "WHEN c.efficiency_unit = 'km_range' THEN 1 ELSE 0 END, "
            "c.efficiency_value DESC, c.year DESC",
            [],
        )
    if resolved_tsq:
        return (
            "ts_rank_cd(c.search_tsv, to_tsquery('simple', ?)) DESC, "
            "CASE WHEN c.availability = 'sellable' THEN 0 ELSE 1 END, "
            "c.has_price_drop DESC, c.year DESC",
            [resolved_tsq],
        )
    return (
        "CASE WHEN c.availability = 'sellable' THEN 0 ELSE 1 END, "
        "c.is_certified DESC, c.has_price_drop DESC, "
        "CASE WHEN c.year IS NULL THEN 1 ELSE 0 END, c.year DESC, c.kms ASC",
        [],
    )


_GLOBAL_FACETS_CACHE: dict[tuple[str, str], list[dict[str, Any]]] = {}

_FACET_SPECS: tuple[tuple[str, str, int, tuple[str, ...]], ...] = (
    ("fuels", "c.fuel_norm", 8, ("fuels",)),
    ("transmissions", "c.transmission_norm", 4, ("transmissions",)),
    ("body_types", "c.body_type_norm", 8, ("body_types",)),
    ("cities", "c.city_norm", 20, ("cities", "metros")),
    ("metros", "c.metro_norm", 15, ("cities", "metros")),
    ("makes", "c.make_norm", 20, ("makes",)),
    ("dealer_types", "c.dealer_type", 2, ("dealer_types",)),
)


def _compute_facets(
    conn: DbConnection,
    filters: SearchFilters,
    base_where: str,
    base_params: list[Any],
    uses_fts: bool,
    resolved_tsq: str | None = None,
) -> dict[str, Any]:
    """Compute disjunctive facets from car_search_index using global cache + GROUPING SETS."""
    relaxed_cache: dict[tuple[str, ...], tuple[str, list[Any]]] = {}
    groups: dict[tuple[str, tuple[Any, ...]], list[tuple[str, str, int]]] = {}
    group_params: dict[tuple[str, tuple[Any, ...]], list[Any]] = {}

    for dim_name, col, lim, relax_fields in _FACET_SPECS:
        has_active_dim = any(bool(getattr(filters, rf)) for rf in relax_fields)
        if has_active_dim:
            cached_where = relaxed_cache.get(relax_fields)
            if cached_where is None:
                f_sub = filters.model_copy(deep=True)
                for rf in relax_fields:
                    setattr(f_sub, rf, [])
                w_sql, p_sql, _ = _build_where_clause(f_sub, resolved_tsq=resolved_tsq)
                cached_where = (w_sql, p_sql)
                relaxed_cache[relax_fields] = cached_where
            else:
                w_sql, p_sql = cached_where
        else:
            w_sql, p_sql = base_where, base_params

        g_key = (w_sql, tuple(p_sql))
        groups.setdefault(g_key, []).append((dim_name, col, lim))
        group_params[g_key] = p_sql

    out: dict[str, list[dict[str, Any]]] = {}
    meta_sig: str | None = None

    for g_key, dims in groups.items():
        w_sql, _ = g_key
        p_sql = group_params[g_key]
        is_global = not uses_fts and not p_sql
        uncached_dims: list[tuple[str, str, int]] = []

        if is_global:
            if meta_sig is None:
                max_upd = conn.execute(
                    "SELECT current_schema(), MAX(updated_at), COUNT(*) FROM car_search_index"
                ).fetchone()
                meta_sig = f"{max_upd[0]}|{max_upd[1]}|{max_upd[2]}" if max_upd else "default|None|0"
            for dim_name, col, lim in dims:
                cached = _GLOBAL_FACETS_CACHE.get((f"{w_sql}|{col}|{lim}", meta_sig))
                if cached is not None:
                    out[dim_name] = cached
                else:
                    uncached_dims.append((dim_name, col, lim))
        else:
            uncached_dims = dims

        if not uncached_dims:
            continue

        if len(uncached_dims) == 1:
            dim_name, col, lim = uncached_dims[0]
            rows = conn.execute(
                f"SELECT {col} AS val, COUNT(*) AS cnt FROM car_search_index c WHERE {w_sql} AND {col} IS NOT NULL GROUP BY {col} ORDER BY cnt DESC LIMIT ?",
                [*p_sql, lim],
            ).fetchall()
            dim_rows = [{"value": r["val"], "count": r["cnt"]} for r in rows]
            out[dim_name] = dim_rows
            if is_global and meta_sig is not None:
                if len(_GLOBAL_FACETS_CACHE) > 64:
                    _GLOBAL_FACETS_CACHE.clear()
                _GLOBAL_FACETS_CACHE[(f"{w_sql}|{col}|{lim}", meta_sig)] = dim_rows
        else:
            case_parts = " ".join(f"WHEN GROUPING({col}) = 0 THEN '{name}'" for name, col, _ in uncached_dims)
            coalesce_parts = ", ".join(col for _, col, _ in uncached_dims)
            gsets = ", ".join(f"({col})" for _, col, _ in uncached_dims)
            rows = conn.execute(
                f"SELECT CASE {case_parts} END AS dim, COALESCE({coalesce_parts}) AS val, COUNT(*) AS cnt "
                f"FROM car_search_index c WHERE {w_sql} GROUP BY GROUPING SETS ({gsets})",
                p_sql,
            ).fetchall()
            buckets: dict[str, list[dict[str, Any]]] = {name: [] for name, _, _ in uncached_dims}
            for r in rows:
                dim = r["dim"]
                val = r["val"]
                if dim and val is not None:
                    buckets[dim].append({"value": val, "count": r["cnt"]})
            for dim_name, col, lim in uncached_dims:
                sorted_rows = sorted(buckets[dim_name], key=lambda x: (-x["count"], str(x["value"])))[:lim]
                out[dim_name] = sorted_rows
                if is_global and meta_sig is not None:
                    if len(_GLOBAL_FACETS_CACHE) > 64:
                        _GLOBAL_FACETS_CACHE.clear()
                    _GLOBAL_FACETS_CACHE[(f"{w_sql}|{col}|{lim}", meta_sig)] = sorted_rows

    return {name: out.get(name, []) for name, _, _, _ in _FACET_SPECS}


def _check_budget_ambiguity(conn: DbConnection, filters: SearchFilters, resolved_tsq: str | None = None) -> list[dict[str, Any]]:
    """Detect Indian unit ambiguity like 'under 10k' (EMI vs 10 Lakhs)."""
    flags: list[dict[str, Any]] = []
    if filters.max_price_inr is not None and 0 < filters.max_price_inr <= 50000:
        emi_filters = filters.model_copy(deep=True)
        emi_filters.max_emi_inr = filters.max_price_inr
        emi_filters.max_price_inr = None
        w_emi, p_emi, _ = _build_where_clause(emi_filters, resolved_tsq=resolved_tsq)
        emi_count = conn.execute(
            f"SELECT COUNT(*) FROM car_search_index c WHERE {w_emi}",
            p_emi,
        ).fetchone()[0]

        lakh_amount = filters.max_price_inr * 100 if filters.max_price_inr >= 1000 else filters.max_price_inr * 100000
        lakh_filters = filters.model_copy(deep=True)
        lakh_filters.max_price_inr = lakh_amount
        w_lakh, p_lakh, _ = _build_where_clause(lakh_filters, resolved_tsq=resolved_tsq)
        lakh_count = conn.execute(
            f"SELECT COUNT(*) FROM car_search_index c WHERE {w_lakh}",
            p_lakh,
        ).fetchone()[0]

        flags.append(
            {
                "type": "possible_emi_vs_lakh",
                "raw_amount": filters.max_price_inr,
                "emi_option": {"max_emi_inr": filters.max_price_inr, "match_count": emi_count},
                "lakh_option": {"max_price_inr": lakh_amount, "match_count": lakh_count},
            }
        )
    return flags


def _compute_relaxations(conn: DbConnection, filters: SearchFilters, resolved_tsq: str | None = None) -> list[dict[str, Any]]:
    """When exact query yields 0 results, test relaxing one constraint at a time."""
    suggestions: list[dict[str, Any]] = []
    candidates: list[tuple[str, str, SearchFilters]] = []

    if filters.text_query:
        f = filters.model_copy(deep=True)
        f.text_query = None
        candidates.append(("drop_text_query", f"Search without keyword '{filters.text_query}'", f))
    if filters.models:
        f = filters.model_copy(deep=True)
        f.models = []
        candidates.append(("drop_model", "Search across all car models", f))
    if filters.makes:
        f = filters.model_copy(deep=True)
        f.makes = []
        candidates.append(("drop_make", "Search across all brands", f))
    if filters.cities or filters.metros or filters.rto_states:
        f = filters.model_copy(deep=True)
        f.cities = []
        f.metros = []
        f.rto_states = []
        candidates.append(("drop_location", "Search across all Indian cities", f))
    if filters.max_price_inr and filters.max_price_inr >= 100000:
        f = filters.model_copy(deep=True)
        f.max_price_inr = int(filters.max_price_inr * 1.25)
        candidates.append(("expand_budget_25pct", f"Increase budget by 25% (to ₹{f.max_price_inr / 100000:.1f}L)", f))
    if filters.max_emi_inr and filters.max_emi_inr > 0:
        f = filters.model_copy(deep=True)
        f.max_emi_inr = int(filters.max_emi_inr * 1.25)
        candidates.append(("expand_emi_25pct", f"Increase max EMI by 25% (to ₹{f.max_emi_inr:,}/mo)", f))
    if filters.fuels:
        f = filters.model_copy(deep=True)
        f.fuels = []
        candidates.append(("drop_fuel", "Include all fuel types", f))
    if filters.transmissions:
        f = filters.model_copy(deep=True)
        f.transmissions = []
        candidates.append(("drop_transmission", "Include both Manual & Automatic", f))
    if filters.body_types:
        f = filters.model_copy(deep=True)
        f.body_types = []
        candidates.append(("drop_body_type", "Include all body types", f))
    if filters.max_kms is not None:
        f = filters.model_copy(deep=True)
        f.max_kms = int(filters.max_kms * 1.5)
        candidates.append(("expand_kms", f"Allow odometer up to {f.max_kms:,} km", f))
    if filters.min_year is not None:
        f = filters.model_copy(deep=True)
        f.min_year = filters.min_year - 2
        candidates.append(("expand_year", f"Include cars from {f.min_year} onwards", f))
    if filters.great_deals_only:
        f = filters.model_copy(deep=True)
        f.great_deals_only = False
        candidates.append(("drop_great_deals", "Include Fair Price & market listings", f))
    if filters.colors:
        f = filters.model_copy(deep=True)
        f.colors = []
        candidates.append(("drop_colors", "Include all exterior colours", f))
    if filters.unregistered_only:
        f = filters.model_copy(deep=True)
        f.unregistered_only = False
        candidates.append(("drop_unregistered", "Include registered cars as well", f))
    if filters.seven_seater_only:
        f = filters.model_copy(deep=True)
        f.seven_seater_only = False
        candidates.append(("drop_seven_seater", "Include 5-seater options too", f))
    if filters.dealer_types or filters.sources:
        f = filters.model_copy(deep=True)
        f.dealer_types = []
        f.sources = []
        candidates.append(("drop_seller", "Include both Local Showrooms & National Hubs", f))

    if not candidates:
        return suggestions

    select_exprs: list[str] = []
    all_params: list[Any] = []
    for idx, (_key, _label, f) in enumerate(candidates):
        tsq = resolved_tsq if f.text_query else None
        w, p, _ = _build_where_clause(f, resolved_tsq=tsq)
        select_exprs.append(f"(SELECT COUNT(*) FROM car_search_index c WHERE {w}) AS c{idx}")
        all_params.extend(p)

    row = conn.execute("SELECT " + ", ".join(select_exprs), all_params).fetchone()
    if row is not None:
        for idx, (key, label, f) in enumerate(candidates):
            cnt = int(row[f"c{idx}"])
            if cnt > 0:
                suggestions.append({"action": key, "label": label, "match_count": cnt, "filters": f.model_dump()})
    return suggestions


_CSI_CARD_COLS = (
    "c.source, c.listing_id, c.dealer_type, c.canonical_reg_no, c.duplicate_refs_json, "
    "c.make_norm, c.model_norm, c.body_type_norm, c.fuel_norm, c.transmission_norm, "
    "c.gearbox_detail, c.city_norm, c.metro_norm, c.availability, c.emi_est_inr, "
    "c.efficiency_value, c.efficiency_unit, c.efficiency_source, "
    "c.arai_efficiency_value, c.arai_efficiency_unit, c.arai_efficiency_source, "
    "c.user_efficiency_value, c.user_efficiency_unit, c.user_efficiency_source, "
    "c.cohort_median_inr, c.price_vs_market_pct, c.deal_badge, c.cohort_size, "
    "c.year, c.kms, c.owner_number, c.is_certified, c.price_inr, c.savings_inr, "
    "c.has_price_drop"
)


def search_cars(
    conn: DbConnection,
    filters: SearchFilters,
    limit: int = 24,
    offset: int = 0,
    include_facets: bool = True,
) -> dict[str, Any]:
    ensure_search_index(conn, force_count_check=False)
    resolved_tsq = _to_pg_tsquery(filters.text_query)
    where_sql, params, uses_fts = _build_where_clause(filters, resolved_tsq=resolved_tsq)

    total = conn.execute(
        f"SELECT COUNT(*) FROM car_search_index c WHERE {where_sql}",
        params,
    ).fetchone()[0]

    if total == 0 and filters.text_query:
        fuzzy_q = _build_fuzzy_tsquery(conn, filters.text_query)
        if fuzzy_q:
            resolved_tsq = fuzzy_q
            where_sql, params, uses_fts = _build_where_clause(filters, resolved_tsq=resolved_tsq)
            total = conn.execute(
                f"SELECT COUNT(*) FROM car_search_index c WHERE {where_sql}",
                params,
            ).fetchone()[0]

    order_sql, order_params = _order_by(filters.sort_by, resolved_tsq, filters.fuels)
    rows = (
        conn.execute(
            f"""
            WITH page AS (
                SELECT ROW_NUMBER() OVER () AS _rn, p.*
                FROM (
                    SELECT {_CSI_CARD_COLS}
                    FROM car_search_index c
                    WHERE {where_sql}
                    ORDER BY {order_sql}
                    LIMIT ? OFFSET ?
                ) p
            )
            SELECT page.*, l.url, l.title, l.make, l.model, l.fuel_type, l.transmission,
                   l.body_type, l.ownership, l.color, l.rto, l.location, l.price_raw,
                   l.market_price_inr, l.status, l.image_url
            FROM page
            JOIN listings l ON l.source = page.source AND l.listing_id = page.listing_id
            WHERE l.is_active = 1
            ORDER BY page._rn
            """,
            [*params, *order_params, limit, offset],
        ).fetchall()
        if limit > 0 and total > 0
        else []
    )

    items = [_row_to_card(r) for r in rows]
    ambiguity = _check_budget_ambiguity(conn, filters, resolved_tsq=resolved_tsq)
    relaxations = _compute_relaxations(conn, filters, resolved_tsq=resolved_tsq) if total == 0 else []
    facets = _compute_facets(conn, filters, where_sql, params, uses_fts, resolved_tsq=resolved_tsq) if include_facets else {}

    return {
        "total_matches": total,
        "items": items,
        "facets": facets,
        "ambiguity_flags": ambiguity,
        "relaxations": relaxations,
        "applied_filters": filters.model_dump(),
    }


def diversify_candidates(
    items: list[dict[str, Any]],
    *,
    limit: int = 24,
    per_model_cap: int = 1,
    sort_by: str = "relevance",
) -> list[dict[str, Any]]:
    """Deduplicate identical multi-city virtual clones and promote model variety for broad queries."""
    if len(items) <= 1:
        return items[:limit]

    # Step 1: suppress identical (make, model, year, kms, price) multi-city clones from flooding top results
    unique_specs: list[dict[str, Any]] = []
    clone_overflow: list[dict[str, Any]] = []
    seen_sigs: set[tuple[Any, ...]] = set()
    for it in items:
        sig = (
            (it.get("make") or "").strip().lower(),
            (it.get("model") or "").strip().lower(),
            it.get("year"),
            it.get("kms"),
            it.get("price_inr"),
        )
        if sig in seen_sigs:
            clone_overflow.append(it)
        else:
            seen_sigs.add(sig)
            unique_specs.append(it)

    # Step 2: cap repetitions of the same (make, model) so top results span distinct models
    chosen: list[dict[str, Any]] = []
    model_overflow: list[dict[str, Any]] = []
    model_counts: dict[tuple[str, str], int] = {}
    overflow_cap = max(per_model_cap, 2) if per_model_cap == 1 else per_model_cap + 2
    for it in unique_specs:
        key = ((it.get("make") or "").strip().lower(), (it.get("model") or "").strip().lower())
        cnt = model_counts.get(key, 0)
        if cnt < per_model_cap:
            chosen.append(it)
            model_counts[key] = cnt + 1
        elif cnt < overflow_cap:
            model_overflow.append(it)
            model_counts[key] = cnt + 1

    out = (chosen + model_overflow)[:limit]
    if len(out) < limit and clone_overflow:
        out = (out + clone_overflow)[:limit]
    if sort_by == "price_asc":
        out.sort(key=lambda x: (1 if not x.get("price_inr") or x["price_inr"] <= 0 else 0, x.get("price_inr") or 0))
    elif sort_by == "price_desc":
        out.sort(key=lambda x: (1 if not x.get("price_inr") or x["price_inr"] <= 0 else 0, -(x.get("price_inr") or 0), -(x.get("year") or 0), x.get("kms") or 0))
    elif sort_by == "emi_desc":
        out.sort(key=lambda x: (1 if not x.get("emi_est_inr") or x["emi_est_inr"] <= 0 else 0, -(x.get("emi_est_inr") or 0), -(x.get("year") or 0)))
    return out


def summarize_matches(conn: DbConnection, filters: SearchFilters) -> dict[str, Any]:
    """Return min/max positive price and source breakdown across all matches for AI grounding."""
    resolved_tsq = _resolve_tsquery(conn, filters.text_query)
    where_sql, params, _ = _build_where_clause(filters, resolved_tsq=resolved_tsq)
    agg = conn.execute(
        f"""
        SELECT MIN(CASE WHEN c.price_inr > 0 THEN c.price_inr END) AS min_price_inr,
               MAX(CASE WHEN c.price_inr > 0 THEN c.price_inr END) AS max_price_inr
        FROM car_search_index c
        WHERE {where_sql}
        """,
        params,
    ).fetchone()
    src_rows = conn.execute(
        f"""
        SELECT c.source, COUNT(*) AS cnt
        FROM car_search_index c
        WHERE {where_sql}
        GROUP BY c.source
        ORDER BY cnt DESC
        LIMIT 8
        """,
        params,
    ).fetchall()
    return {
        "min_price_inr": agg["min_price_inr"] if agg else None,
        "max_price_inr": agg["max_price_inr"] if agg else None,
        "sources": [{"source": r["source"], "count": int(r["cnt"])} for r in src_rows],
    }


def _sanitize_specs(raw_specs: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in raw_specs.items():
        if isinstance(v, str):
            out[k] = _sanitize_text(v) or v
        else:
            out[k] = v
    return out


def _sanitize_benefits(raw_benefits: list[Any]) -> list[str]:
    out: list[str] = []
    for b in raw_benefits:
        cleaned = _sanitize_text(str(b))
        if cleaned:
            out.append(cleaned)
    return out


def get_car_details(conn: DbConnection, refs: list[str]) -> list[dict[str, Any]]:
    ensure_search_index(conn, force_count_check=False)
    results: list[dict[str, Any]] = []
    for ref in refs:
        if ":" not in ref:
            continue
        raw_source, listing_id = ref.split(":", 1)
        source = decode_source(raw_source)
        row = conn.execute(
            """
            SELECT l.*,
                   c.dealer_type AS idx_dealer_type,
                   c.canonical_reg_no, c.duplicate_refs_json,
                   c.make_norm, c.model_norm, c.body_type_norm,
                   c.fuel_norm, c.transmission_norm, c.gearbox_detail,
                   c.city_norm, c.metro_norm,
                   c.availability AS idx_availability,
                   c.emi_est_inr, c.efficiency_value, c.efficiency_unit, c.efficiency_source,
                   c.arai_efficiency_value, c.arai_efficiency_unit, c.arai_efficiency_source,
                   c.user_efficiency_value, c.user_efficiency_unit, c.user_efficiency_source,
                   c.cohort_median_inr, c.price_vs_market_pct, c.deal_badge, c.cohort_size
            FROM listings l
            LEFT JOIN car_search_index c ON c.source = l.source AND c.listing_id = l.listing_id
            WHERE l.source = ? AND l.listing_id = ?
            """,
            (source, listing_id),
        ).fetchone()
        if not row:
            continue
        hist = conn.execute(
            "SELECT price_inr, price_raw, recorded_at FROM price_history WHERE source = ? AND listing_id = ? ORDER BY recorded_at ASC",
            (source, listing_id),
        ).fetchall()
        card = _row_to_card(row)
        raw_specs = json.loads(row["specs_json"] or "{}")
        raw_benefits = json.loads(row["benefits_json"] or "[]")
        card.update(
            {
                "is_active": bool(row["is_active"]),
                "make_month_year": row["make_month_year"],
                "registration_number": row["registration_number"],
                "registration_type": row["registration_type"],
                "insurance_type": row["insurance_type"],
                "insurance_validity": row["insurance_validity"],
                "description": row["description"],
                "warranty": row["warranty"],
                "modifications": row["modifications"],
                "video_url": row["video_url"],
                "contact_phone": row["contact_phone"],
                "whatsapp_url": row["whatsapp_url"],
                "gallery_images": json.loads(row["gallery_images_json"] or "[]"),
                "benefits": raw_benefits if isinstance(raw_benefits, list) else [],
                "features": json.loads(row["features_json"] or "{}"),
                "specs": raw_specs if isinstance(raw_specs, dict) else {},
                "price_history": [dict(h) for h in hist],
            }
        )
        results.append(card)
    return results


def compare_cars(conn: DbConnection, refs: list[str]) -> dict[str, Any]:
    cars = get_car_details(conn, refs[:4])
    if not cars:
        return {"cars": [], "highlights": {}}

    priced = [c for c in cars if c.get("price_inr")]
    with_kms = [c for c in cars if c.get("kms") is not None]
    with_year = [c for c in cars if c.get("year") is not None]
    with_owners = [c for c in cars if c.get("owner_number") is not None]

    highlights = {
        "lowest_price_ref": min(priced, key=lambda x: x["price_inr"])["ref"] if priced else None,
        "lowest_kms_ref": min(with_kms, key=lambda x: x["kms"])["ref"] if with_kms else None,
        "newest_year_ref": max(with_year, key=lambda x: x["year"])["ref"] if with_year else None,
        "fewest_owners_ref": min(with_owners, key=lambda x: x["owner_number"])["ref"] if with_owners else None,
    }
    return {"cars": cars, "highlights": highlights}


def suggest_similar(conn: DbConnection, ref: str, same_city: bool = False, limit: int = 6) -> list[dict[str, Any]]:
    details = get_car_details(conn, [ref])
    if not details:
        return []
    target = details[0]
    f = SearchFilters(
        body_types=[target["body_type"]] if target.get("body_type") else [],
        cities=[target["city"]] if (same_city and target.get("city")) else [],
        min_price_inr=int(target["price_inr"] * 0.75) if target.get("price_inr") else None,
        max_price_inr=int(target["price_inr"] * 1.25) if target.get("price_inr") else None,
        min_year=(target["year"] - 2) if target.get("year") else None,
        include_reserved=False,
    )
    res = search_cars(conn, f, limit=limit + 1, include_facets=False)
    target_ref = target["ref"]
    return [c for c in res["items"] if c["ref"] != target_ref][:limit]


def get_highlights(conn: DbConnection, limit: int = 12) -> dict[str, Any]:
    """Return price drops, great cohort deals, fresh arrivals, and inventory freshness telemetry."""
    ensure_search_index(conn, force_count_check=False)
    listing_cols = (
        "l.url, l.title, l.make, l.model, l.fuel_type, l.transmission, "
        "l.body_type, l.ownership, l.color, l.rto, l.location, l.price_raw, "
        "l.market_price_inr, l.status, l.image_url"
    )
    drop_rows = conn.execute(
        f"""
        WITH page AS (
            SELECT ROW_NUMBER() OVER () AS _rn, p.*
            FROM (
                SELECT {_CSI_CARD_COLS}
                FROM car_search_index c
                WHERE c.is_primary_dedup = 1
                  AND c.availability IN ('sellable', 'reserved')
                  AND c.has_price_drop = 1
                ORDER BY c.savings_inr DESC, CASE WHEN c.price_inr IS NULL THEN 1 ELSE 0 END, c.year DESC
                LIMIT ?
            ) p
        )
        SELECT page.*, {listing_cols}
        FROM page
        JOIN listings l ON l.source = page.source AND l.listing_id = page.listing_id
        WHERE l.is_active = 1
        ORDER BY page._rn
        """,
        (limit,),
    ).fetchall()

    deal_rows = conn.execute(
        f"""
        WITH page AS (
            SELECT ROW_NUMBER() OVER () AS _rn, p.*
            FROM (
                SELECT {_CSI_CARD_COLS}
                FROM car_search_index c
                WHERE c.is_primary_dedup = 1
                  AND c.availability IN ('sellable', 'reserved')
                  AND c.deal_badge = 'Great Deal'
                ORDER BY c.price_vs_market_pct ASC, c.cohort_size DESC, c.year DESC
                LIMIT ?
            ) p
        )
        SELECT page.*, {listing_cols}
        FROM page
        JOIN listings l ON l.source = page.source AND l.listing_id = page.listing_id
        WHERE l.is_active = 1
        ORDER BY page._rn
        """,
        (limit,),
    ).fetchall()

    fresh_rows = conn.execute(
        f"""
        SELECT {_CSI_CARD_COLS}, {listing_cols}
        FROM listings l
        JOIN car_search_index c ON c.source = l.source AND c.listing_id = l.listing_id
        WHERE l.is_active = 1 AND c.is_primary_dedup = 1 AND c.availability IN ('sellable', 'reserved')
        ORDER BY l.first_seen_at DESC, l.last_seen_at DESC, c.year DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()

    counts = conn.execute(
        """
        SELECT COUNT(*) AS total_active,
               COALESCE(SUM(CASE WHEN c.has_price_drop = 1 THEN 1 ELSE 0 END), 0) AS total_price_drops,
               COALESCE(SUM(CASE WHEN c.deal_badge = 'Great Deal' THEN 1 ELSE 0 END), 0) AS total_great_deals
        FROM car_search_index c
        WHERE c.is_primary_dedup = 1 AND c.availability IN ('sellable', 'reserved')
        """
    ).fetchone()

    last_crawl_at = None
    has_etl = conn.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'etl_runs'"
    ).fetchone()
    if has_etl:
        crawl_row = conn.execute(
            "SELECT MAX(COALESCE(finished_at, started_at)) AS ts FROM etl_runs WHERE status = 'completed' OR finished_at IS NOT NULL"
        ).fetchone()
        if crawl_row and crawl_row["ts"]:
            last_crawl_at = crawl_row["ts"]
    if not last_crawl_at:
        seen_row = conn.execute("SELECT MAX(last_seen_at) AS ts FROM listings WHERE is_active = 1").fetchone()
        last_crawl_at = seen_row["ts"] if seen_row else None

    return {
        "price_drops": [_row_to_card(r) for r in drop_rows],
        "great_deals": [_row_to_card(r) for r in deal_rows],
        "fresh_arrivals": [_row_to_card(r) for r in fresh_rows],
        "stats": {
            "total_active": counts["total_active"] if counts else 0,
            "total_price_drops": counts["total_price_drops"] if counts else 0,
            "total_great_deals": counts["total_great_deals"] if counts else 0,
            "last_crawl_at": last_crawl_at,
            "db_engine": "postgresql",
        },
    }
