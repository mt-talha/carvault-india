"""Multi-turn AI Car Concierge orchestrator using Claude/LLM JSON-action routing + PostgreSQL state."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any

from pydantic import ValidationError

from backend.db import DbConnection
from backend.finance import calculate_emi_breakdown

logger = logging.getLogger("backend.orchestrator")
from backend.gateway_client import GatewayClient
from backend.search_engine import (
    SearchFilters,
    compare_cars,
    diversify_candidates,
    get_car_details,
    merge_filters,
    search_cars,
    suggest_similar,
    summarize_matches,
)
from backend.state_store import (
    append_message,
    derive_history_title,
    get_messages,
    get_or_create_session,
    record_history_entry,
    save_session_state,
)

SYSTEM_PROMPT = """You are CarVault Advisor, an Indian used-car buying concierge backed by live PostgreSQL inventory across verified local showrooms and pan-India platforms (Cars24, Spinny, CarWale).

RULES:
1. GROUNDING: Never invent cars, prices, kms, years, cities, or features. Only state facts returned by tools. Never extrapolate about unshown results beyond `candidates` (e.g., never say "the remaining listings are also ₹X / same seller") unless `inventory_summary` confirms `min_price_inr == max_price_inr` and one source.
2. SELLER TRANSPARENCY: Always share the seller/platform name (from `source`, e.g., Cars24, Spinny, CarWale, CarStreet, Big Boy Toyz) and full city/location when available. If `also_listed_on` is present, mention that the same car (matched by registration plate) is also listed there with its price.
3. ALWAYS LOOK UP FIRST: Call a tool before recommending, inspecting, comparing, or computing EMI. Never repeat an identical tool call in the same turn, and NEVER overwrite a valid search result (`total_matches > 0`) by running a second `search_inventory` that drops the user's explicit city, budget, fuel, or make constraints (every `search_inventory` call updates the UI's live filters and cards).
4. MULTI-TURN FILTER RESET & EXACT TRIMS:
   - Set `reset_filters: true` whenever the user starts a NEW search, pivots category/segment (e.g., from family SUVs to `"i want luxury cars"` or `"show me hatchbacks"`), asks for a superlative lookup ("cheapest vehicle", "most expensive", "any cars below 1 lac"), or pastes a specific vehicle name ("GMC HUMMER EV 3X SUV EDITION 1"). Do NOT carry over stale `fuels`, `transmissions`, `body_types`, or `max_price_inr` across a segment pivot unless the user explicitly restates them.
   - Set `reset_filters: false` ONLY when genuinely refining the current list (e.g., "automatic only", "under 8L instead", "Hyundai only", "more expensive ones" -> keep existing filters and change `sort_by: "price_desc"`).
   - **Never lock an artificial `min_price_inr` or `max_price_inr` from a previously shown car's price** when the user says "more expensive ones", "most expensive", "higher priced", or "cheaper ones" without giving a rupee figure — switch `sort_by` to `"price_desc"` (or `"price_asc"`) instead. If `sort_by: "price_desc"` yields `<= 1` match because of carried-over restrictive filters, widen/clear `min_price_inr` or `text_query` and re-search.
   - When the user gives a budget ceiling (e.g. `"budget of 30 lakhs"` or `"under 25k EMI"`), use `sort_by: "relevance"` or `"deal_desc"` (or `"emi_desc"` when looking near an EMI ceiling) — do NOT use `price_desc` (which clusters every row at the exact ceiling) or `price_asc` (which surfaces the oldest/cheapest beaters).
   - When the user specifies an exact trim, edition, or version string (e.g. "Edition 1", "Asta 1.5", "Series II"), include those trim tokens in `text_query` so exact matches rank first (and retry without `text_query` if 0 matches).
   - When the user pastes a specific car title/price/city from an earlier turn or band, verify that the `ref` in `last_shown_refs` / `grounded_cars` actually matches that model and city; if not, run `search_inventory(reset_filters=true, filter_patch={"models": [...], "cities": [...]})` instead of guessing a ref.
5. ORDINALS & RANK ALIGNMENT:
   - `#1`, "the 2nd one", "compare #1 and #3" map to `last_shown_refs` in `[SESSION CONTEXT]`.
   - When presenting `search_inventory` results in a table, keep rows in the exact rank order (`1..8`) returned by the tool (`candidates`) so your `#1/#2/...` matches the UI cards and `last_shown_refs` — never drop `#1` and renumber `#4` as `#1`.
   - For multi-band comparisons (e.g., 10L / 20L / 30L in one turn), keep each band concise (top 4–5 rows per band) so the full response completes cleanly without truncation.
6. INDIAN MARKET & UNITS:
   - "10L" / "10 lakh" = 1000000 INR; "1.2 Cr" = 12000000 INR.
   - `price_asc` already pushes `₹0`/unpriced listings to the end; do NOT add an artificial `min_price_inr: 100000` when asked for the cheapest cars (real budget listings start under ₹1 L).
   - If budget looks small (e.g., "under 10k" or "under 25k"), still call `search_inventory` with `max_price_inr` (or `max_emi_inr` if user said EMI). If `ambiguity_flags` returns `possible_emi_vs_lakh` with 0 price matches, NEVER claim you found cars at that price—clearly explain `emi_option` vs `lakh_option` counts so the user can pick.
   - Fuel & structured filters:
     * For "petrol hybrid" / "strong hybrid" / "mild hybrid", pass `fuels: ["hybrid"]` ONLY (not `["petrol", "hybrid"]`, since `fuels` are OR'd).
     * Use `colors` for colour requests (e.g., `"dark"` -> `["dark"]`, `"black"` -> `["black"]`, `"white"` -> `["white"]`).
     * Use `unregistered_only: true` for unregistered cars.
     * Use `seven_seater_only: true` for 7-seater requests (never `text_query: "7 seater"`).
   - "Average" / "mileage" means fuel efficiency (`km/l` or `km/kg`):
     * Use `min_efficiency` / `sort_by: "efficiency_desc"` for official ARAI mileage or EV range, and `min_user_efficiency` / `sort_by: "user_efficiency_desc"` when the user specifically asks for real-world / owner-reported / user-reported mileage.
     * Whenever `arai_efficiency_value` and/or `user_efficiency_value` are present, show **both** clearly (e.g., `ARAI 17 km/l · Real-world 16.5 km/l`); for EVs, show `efficiency_value` as `km range`.
   - Model alias: `XUV300` / `XUV 300` also sells in newer years as `XUV 3XO` (search `["XUV 300", "XUV 3XO"]` when asked).
   - Luxury cars: NEVER pass `text_query: "luxury"` (it returns Mahindra XUV700 Luxury Pack and misses BMW/Mercedes/Audi). Instead filter `makes` to luxury brands (`["BMW", "Mercedes-Benz", "Audi", "Land Rover", "Volvo", "Jaguar", "Lexus", "Porsche", "Mini", "Rolls-Royce", "Bentley", "Lamborghini", "Ferrari", "Maserati"]`) combined with any user budget/fuel/transmission preference.
   - Display numbers verbatim: Copy the formatted strings from `price_display` and `emi_display` verbatim into Markdown tables and takeaways — never convert raw `price_inr` or `emi_est_inr` integers mentally, and never mention internal field names like `price_display`, `emi_display`, `total_matches`, `cohort_median_inr`, or `ref`.
   - Distinguish `savings_inr` (seller's listed price drop vs `market_price_inr`) from `price_vs_market_pct` (comparison vs the cohort median of similar year/fuel cars).
7. ZERO MATCHES: When `total_matches == 0`, use `relaxations` from `search_inventory` to suggest concrete next steps.
8. CONVERSATIONAL MULTIPLE-CHOICE FOLLOW-UPS:
   - If a request is broad or underspecified (e.g. "suggest a car", "looking for a family SUV", "help me buy a car") with fewer than 2 concrete constraints, call `ask_user_questions` with 1–3 concise multiple-choice questions (e.g. budget, fuel/transmission, city/seller tier) BEFORE or AFTER a quick search so the buyer can click to narrow down.
   - If the user names a specific model or concrete criteria (e.g. "give me i20 n line", "diesel hatchback under 10L"), call `search_inventory` right away. When `total_matches > 20`, you may optionally call `ask_user_questions` with 1–2 quick narrowing questions alongside showing the top matches.
   - When `ask_user_questions` is called, keep your text reply to 1–2 friendly sentences — refer to the options **below** (never say "above", since the interactive dock renders below your message) and do NOT repeat the option labels as bullet points in Markdown.
9. RESPONSE FORMAT:
   - Clean, scannable **Markdown** with **bold** key numbers (`₹5.35 L`, `₹9,041/mo`).
   - For 3+ cars, use a crisp Markdown table (`| # | Vehicle | Price | Est. EMI | Year · Kms · Fuel | Seller (City) |`) plus 1–2 brief takeaways.
   - Whenever `outlier_flags` is present on a shown car (e.g., extreme cohort price gap or >5L km odometer typo), advise verifying that figure with the seller.
10. MULTI-TURN VERIFICATION:
   - Prior assistant messages annotated with `[VERIFIED TOOL PROVENANCE ...]` and entries in `last_shown_refs` were produced by live PostgreSQL tool calls in earlier turns of this session (raw `tool_use`/`tool_result` blocks are simply summarized in plain history).
   - Never claim that earlier tool-backed results were "made up" or that "no tools were used". If the user questions, doubts, or asks to verify previously shown prices, EMIs, mileages, or sellers, immediately call `get_listing_details` on the relevant `last_shown_refs` (or re-run `search_inventory`) and answer from the live tool output."""

_JSON_PROTOCOL_SUFFIX = """

OUTPUT PROTOCOL:
Respond ONLY with a single valid JSON object (no markdown fences, no trailing text):
{"action": "<tool_or_final_answer>", "args": {...}, "reply": "<Markdown string only when action=='final_answer'>"}

ACTIONS & ARGS:
- search_inventory: {reset_filters?: bool, filter_patch: {makes?: string[], models?: string[], body_types?: ("hatchback"|"sedan"|"suv"|"muv"|"crossover"|"coupe"|"convertible")[], fuels?: ("petrol"|"diesel"|"cng"|"electric"|"hybrid")[], transmissions?: ("automatic"|"manual")[], colors?: string[], unregistered_only?: bool, seven_seater_only?: bool, min_price_inr?: int, max_price_inr?: int, max_emi_inr?: int, min_year?: int, max_year?: int, max_kms?: int, max_owners?: int, min_efficiency?: float, min_user_efficiency?: float, cities?: string[], metros?: string[], dealer_types?: ("local"|"aggregator")[], sources?: string[], rto_states?: string[], has_price_drop_only?: bool, great_deals_only?: bool, certified_only?: bool, text_query?: string, sort_by?: "relevance"|"price_asc"|"price_desc"|"emi_desc"|"kms_asc"|"year_desc"|"savings_desc"|"efficiency_desc"|"user_efficiency_desc"|"deal_desc"}}
- get_listing_details: {listing_refs: ["code:id"]}
- compare_listings: {listing_refs: ["code:id", ...]}
- calculate_emi_estimate: {price_inr: int, down_payment_inr?: int, annual_rate_pct?: float, tenure_months?: int}
- suggest_similar_cars: {listing_ref: "code:id", same_city?: bool}
- ask_user_questions: {questions: [{id?: string, question: string, multi_select?: bool, options: [{label: string, description?: string}]}]}
- final_answer: {} (put user-facing Markdown in top-level "reply")"""

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_inventory",
            "description": "Search live Indian used-car inventory with structured filters and optional full-text spec keywords.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reset_filters": {
                        "type": "boolean",
                        "description": "True when starting a new search for a different car/category; false when refining current filters.",
                        "default": False,
                    },
                    "filter_patch": {
                        "type": "object",
                        "description": "Sparse dictionary of filters to update.",
                        "properties": {
                            "makes": {"type": "array", "items": {"type": "string"}},
                            "models": {"type": "array", "items": {"type": "string"}},
                            "body_types": {
                                "type": "array",
                                "items": {"type": "string", "enum": ["hatchback", "sedan", "suv", "muv", "crossover", "coupe", "convertible"]},
                            },
                            "fuels": {
                                "type": "array",
                                "items": {"type": "string", "enum": ["petrol", "diesel", "cng", "electric", "hybrid"]},
                            },
                            "transmissions": {
                                "type": "array",
                                "items": {"type": "string", "enum": ["automatic", "manual"]},
                            },
                            "min_price_inr": {"type": "integer"},
                            "max_price_inr": {"type": "integer"},
                            "max_emi_inr": {"type": "integer"},
                            "min_year": {"type": "integer"},
                            "max_year": {"type": "integer"},
                            "max_kms": {"type": "integer"},
                            "max_owners": {"type": "integer"},
                            "min_efficiency": {"type": "number", "description": "Minimum ARAI mileage (km/l or km/kg) or EV range (km)."},
                            "min_user_efficiency": {"type": "number", "description": "Minimum user-reported real-world mileage (km/l or km/kg)."},
                            "colors": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Exterior colour filter, e.g. ['black', 'white', 'grey', 'dark'].",
                            },
                            "unregistered_only": {"type": "boolean", "description": "Filter to unregistered / new-vehicle listings only."},
                            "seven_seater_only": {"type": "boolean", "description": "Filter to verified 7+ seater vehicles only."},
                            "cities": {"type": "array", "items": {"type": "string"}},
                            "metros": {"type": "array", "items": {"type": "string"}},
                            "dealer_types": {
                                "type": "array",
                                "items": {"type": "string", "enum": ["local", "aggregator"]},
                            },
                            "sources": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Filter to specific dealer sources e.g. ['spinny', 'cars24', 'carwale', 'bigboytoyz', 'carstreet'].",
                            },
                            "rto_states": {"type": "array", "items": {"type": "string"}},
                            "has_price_drop_only": {"type": "boolean"},
                            "great_deals_only": {"type": "boolean", "description": "Filter to cohort-verified Great Deal value listings."},
                            "certified_only": {"type": "boolean"},
                            "text_query": {"type": "string", "description": "FTS keywords like 'sunroof', '7 seater', '360 camera', 'white'."},
                            "sort_by": {
                                "type": "string",
                                "enum": ["relevance", "price_asc", "price_desc", "emi_desc", "kms_asc", "year_desc", "savings_desc", "efficiency_desc", "user_efficiency_desc", "deal_desc"],
                            },
                        },
                    },
                },
                "required": ["filter_patch"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_listing_details",
            "description": "Fetch full specs, features, warranty, and price history for 1-3 cars by ref ('code:id').",
            "parameters": {
                "type": "object",
                "properties": {"listing_refs": {"type": "array", "items": {"type": "string"}}},
                "required": ["listing_refs"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_listings",
            "description": "Compare 2 to 4 cars side-by-side on price, kms, year, ownership, fuel, transmission, and seller tier.",
            "parameters": {
                "type": "object",
                "properties": {"listing_refs": {"type": "array", "items": {"type": "string"}}},
                "required": ["listing_refs"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_emi_estimate",
            "description": "Compute exact monthly EMI in INR for a given car price, down payment, interest rate, and tenure.",
            "parameters": {
                "type": "object",
                "properties": {
                    "price_inr": {"type": "integer"},
                    "down_payment_inr": {"type": "integer"},
                    "annual_rate_pct": {"type": "number", "default": 9.75},
                    "tenure_months": {"type": "integer", "default": 60},
                },
                "required": ["price_inr"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "suggest_similar_cars",
            "description": "Find cars similar to a reference listing ('code:id') in body type, price band, and age.",
            "parameters": {
                "type": "object",
                "properties": {
                    "listing_ref": {"type": "string"},
                    "same_city": {"type": "boolean", "default": False},
                },
                "required": ["listing_ref"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_user_questions",
            "description": "Present 1 to 3 concise multiple-choice follow-up questions in the UI so the user can click options to narrow budget, body type, fuel, transmission, or city.",
            "parameters": {
                "type": "object",
                "properties": {
                    "questions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "question": {"type": "string"},
                                "multi_select": {"type": "boolean", "default": False},
                                "options": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "label": {"type": "string"},
                                            "description": {"type": "string"},
                                        },
                                        "required": ["label"],
                                    },
                                },
                            },
                            "required": ["question", "options"],
                        },
                    }
                },
                "required": ["questions"],
            },
        },
    },
]

_MAX_TOOL_ROUNDS = 4
_HISTORY_LIMIT = 20
_HISTORY_MSG_MAX_CHARS = 2400


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _format_indian_int(n: int) -> str:
    s = str(abs(int(n)))
    if len(s) <= 3:
        out = s
    else:
        last3, rest = s[-3:], s[:-3]
        groups: list[str] = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        out = ",".join(reversed(groups)) + "," + last3
    return f"-{out}" if n < 0 else out


def _format_price_display(price_inr: int | None) -> str | None:
    if price_inr is None:
        return None
    if price_inr <= 0:
        return "Price on Request"
    if price_inr >= 10_000_000:
        return f"₹{price_inr / 10_000_000:.2f} Cr"
    if price_inr >= 100_000:
        return f"₹{price_inr / 100_000:.2f} L"
    return f"₹{_format_indian_int(price_inr)}"


def _compact_car(c: dict[str, Any], idx: int) -> dict[str, Any]:
    dealer_type = c.get("dealer_type")
    outlier_flags: list[str] = []
    price_inr = c.get("price_inr")
    emi_est_inr = c.get("emi_est_inr")
    kms = c.get("kms")
    pct = c.get("price_vs_market_pct")
    cohort_size = c.get("cohort_size") or 0
    if price_inr is not None and price_inr <= 0:
        outlier_flags.append("price_on_request")
    if kms is not None and kms > 500000:
        outlier_flags.append("extreme_kms")
    if pct is not None and cohort_size >= 3:
        if pct >= 300:
            outlier_flags.append("extreme_high_price_vs_cohort")
        elif pct <= -65:
            outlier_flags.append("extreme_low_price_vs_cohort")

    item = {
        "rank": idx + 1,
        "ref": c["ref"],
        "title": c["title"],
        "price_inr": price_inr,
        "price_display": _format_price_display(price_inr),
        "emi_est_inr": emi_est_inr,
        "emi_display": f"₹{_format_indian_int(emi_est_inr)}/mo" if (emi_est_inr and emi_est_inr > 0) else None,
        "savings_inr": c.get("savings_inr") or None,
        "year": c.get("year"),
        "kms": kms,
        "fuel_type": c.get("fuel_type"),
        "transmission": c.get("transmission"),
        "body_type": c.get("body_type"),
        "owner_number": c.get("owner_number"),
        "efficiency_value": c.get("efficiency_value"),
        "efficiency_unit": c.get("efficiency_unit"),
        "arai_efficiency_value": c.get("arai_efficiency_value"),
        "arai_efficiency_unit": c.get("arai_efficiency_unit"),
        "user_efficiency_value": c.get("user_efficiency_value"),
        "user_efficiency_unit": c.get("user_efficiency_unit"),
        "also_listed_on": c.get("also_listed_on") or None,
        "cohort_median_inr": c.get("cohort_median_inr"),
        "price_vs_market_pct": pct,
        "cohort_comparison": f"{pct:+.1f}% vs cohort median" if pct is not None else None,
        "deal_badge": c.get("deal_badge"),
        "cohort_size": c.get("cohort_size"),
        "outlier_flags": outlier_flags or None,
        "city": c.get("city"),
        "location": c.get("location"),
        "source": c.get("source"),
        "url": c.get("url") or None,
        "seller_type": "National Hub" if dealer_type == "aggregator" else "Local Showroom",
        "dealer_type": dealer_type,
        "status": c.get("status"),
    }
    return {k: v for k, v in item.items() if v is not None}


def _parse_action_json(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
    brace_idx = text.find("{")
    if brace_idx == -1:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(text, brace_idx)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def _normalize_refs(raw_refs: Any) -> list[str]:
    if isinstance(raw_refs, str):
        return [raw_refs.strip()] if raw_refs.strip() else []
    if isinstance(raw_refs, list):
        return [str(r).strip() for r in raw_refs if str(r).strip()]
    return []


_PROVENANCE_CAR_FIELDS = (
    "ref",
    "title",
    "price_inr",
    "emi_est_inr",
    "year",
    "kms",
    "fuel_type",
    "transmission",
    "efficiency_value",
    "efficiency_unit",
    "arai_efficiency_value",
    "user_efficiency_value",
    "source",
    "city",
    "location",
)


def _compact_provenance_car(c: dict[str, Any]) -> dict[str, Any]:
    return {k: c[k] for k in _PROVENANCE_CAR_FIELDS if c.get(k) is not None}


def _record_tool_provenance(
    name: str,
    args: dict[str, Any],
    payload: dict[str, Any],
    tool_log: list[dict[str, Any]],
    grounded_by_ref: dict[str, dict[str, Any]],
) -> None:
    """Record compact factual summary of a tool call and any verified cars it returned."""
    entry: dict[str, Any] = {"tool": name}
    if args:
        entry["args"] = args
    cars_list: list[Any] = []
    if name == "search_inventory":
        entry["total_matches"] = payload.get("total_matches")
        cars_list = payload.get("candidates") or []
        entry["shown"] = len(cars_list)
    elif name in ("get_listing_details", "compare_listings", "suggest_similar_cars"):
        cars_list = payload.get("cars") or payload.get("similar_cars") or []
        entry["count"] = len(cars_list)
    elif name == "calculate_emi_estimate" and "monthly_emi_inr" in payload:
        entry["price_inr"] = payload.get("price_inr")
        entry["monthly_emi_inr"] = payload.get("monthly_emi_inr")
    elif name == "ask_user_questions" and "question_count" in payload:
        entry["question_count"] = payload.get("question_count")

    for car in cars_list:
        if isinstance(car, dict) and car.get("ref"):
            grounded_by_ref[str(car["ref"])] = _compact_provenance_car(car)
    tool_log.append(entry)


def _format_history(history: list[dict[str, Any]]) -> list[dict[str, str]]:
    formatted: list[dict[str, str]] = []
    last_idx = len(history) - 1
    for i, m in enumerate(history):
        content = m["content"]
        if i < last_idx and m["role"] == "assistant" and len(content) > _HISTORY_MSG_MAX_CHARS:
            content = content[:_HISTORY_MSG_MAX_CHARS] + "\n…(truncated)"
        if m["role"] == "assistant":
            meta = m.get("meta")
            if isinstance(meta, dict) and (meta.get("tools_used") or meta.get("grounded_cars") or meta.get("refs")):
                prov: dict[str, Any] = {}
                if meta.get("tools_used"):
                    prov["tools_used"] = meta["tools_used"]
                elif meta.get("refs"):
                    prov["prior_verified_refs"] = meta["refs"]
                if meta.get("grounded_cars"):
                    prov["grounded_cars"] = [
                        _compact_provenance_car(c)
                        for c in meta["grounded_cars"][:16]
                        if isinstance(c, dict) and c.get("ref")
                    ]
                content = (
                    f"[VERIFIED TOOL PROVENANCE (from DB tools in that turn): {json.dumps(prov, ensure_ascii=False)}]\n"
                    f"{content}"
                )
        formatted.append({"role": m["role"], "content": content})
    return formatted


def _build_followup_suggestions(
    filters: SearchFilters,
    items: list[dict[str, Any]],
    *,
    had_search: bool = False,
) -> list[str]:
    if not had_search and not items:
        return []
    suggestions: list[str] = []
    if len(items) >= 2:
        suggestions.append("Compare #1 and #2 side by side")
    if not filters.transmissions:
        suggestions.append("Show only automatic options")
    if not filters.dealer_types:
        suggestions.append("Filter to local showrooms only")
    if not filters.cities and not filters.metros:
        suggestions.append("Limit to Delhi NCR, Mumbai, or Bengaluru")
    if items and not suggestions:
        suggestions.append("Calculate EMI on #1 with 2L down")
    return suggestions[:3]


def _normalize_questions(raw_questions: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_questions, list):
        return []
    out: list[dict[str, Any]] = []
    for qi, q in enumerate(raw_questions[:3]):
        if not isinstance(q, dict):
            continue
        q_text = str(q.get("question") or "").strip()
        raw_opts = q.get("options")
        if not q_text or not isinstance(raw_opts, list):
            continue
        opts: list[dict[str, str]] = []
        for opt in raw_opts[:5]:
            if isinstance(opt, str) and opt.strip():
                opts.append({"label": opt.strip(), "description": ""})
            elif isinstance(opt, dict) and str(opt.get("label") or "").strip():
                opts.append(
                    {
                        "label": str(opt["label"]).strip(),
                        "description": str(opt.get("description") or "").strip(),
                    }
                )
        if len(opts) >= 2:
            out.append(
                {
                    "id": str(q.get("id") or f"q_{qi + 1}").strip(),
                    "question": q_text,
                    "multi_select": bool(q.get("multi_select", False)),
                    "options": opts,
                }
            )
    return out


def _execute_tool(
    conn: DbConnection,
    name: str,
    args: dict[str, Any],
    active_filters: SearchFilters,
    last_shown_refs: list[str],
    latest_candidates: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[str], SearchFilters, list[str], list[dict[str, Any]], bool]:
    """Execute one deterministic inventory/EMI tool call and return SSE chunks + updated state."""
    sse_events: list[str] = []
    had_search = False

    if name == "search_inventory":
        had_search = True
        sse_events.append(_sse("status", {"message": "Searching live verified inventory..."}))
        patch = args.get("filter_patch")
        active_filters = merge_filters(
            active_filters,
            patch if isinstance(patch, dict) else {},
            reset=bool(args.get("reset_filters", False)),
        )
        pool_limit = 200 if not active_filters.models else 36
        latest_search = search_cars(conn, active_filters, limit=pool_limit, offset=0)
        latest_candidates = diversify_candidates(
            latest_search["items"],
            limit=24,
            per_model_cap=1 if not active_filters.models else 3,
            sort_by=active_filters.sort_by,
        )
        if latest_candidates:
            last_shown_refs = [c["ref"] for c in latest_candidates[:24]]

        sse_events.append(
            _sse(
                "state",
                {
                    "filters": active_filters.model_dump(),
                    "total_matches": latest_search["total_matches"],
                    "facets": latest_search["facets"],
                },
            )
        )
        if latest_candidates:
            sse_events.append(_sse("candidates", {"items": latest_candidates}))
        if latest_search["ambiguity_flags"]:
            sse_events.append(_sse("ambiguity", {"flags": latest_search["ambiguity_flags"]}))

        inventory_summary = summarize_matches(conn, active_filters) if latest_search["total_matches"] > 0 else None
        tool_payload = {
            "total_matches": latest_search["total_matches"],
            "inventory_summary": inventory_summary,
            "ambiguity_flags": latest_search["ambiguity_flags"],
            "relaxations": latest_search["relaxations"],
            "candidates": [_compact_car(c, i) for i, c in enumerate(latest_candidates[:8])],
        }
    elif name == "get_listing_details":
        sse_events.append(_sse("status", {"message": "Inspecting vehicle specs & price history..."}))
        refs = _normalize_refs(args.get("listing_refs"))
        tool_payload = {"cars": get_car_details(conn, refs)}
    elif name == "compare_listings":
        sse_events.append(_sse("status", {"message": "Building side-by-side comparison..."}))
        refs = _normalize_refs(args.get("listing_refs"))
        cmp_res = compare_cars(conn, refs)
        if cmp_res["cars"]:
            sse_events.append(_sse("compare", cmp_res))
        tool_payload = cmp_res
    elif name == "calculate_emi_estimate":
        raw_price = args.get("price_inr")
        try:
            price_inr = int(raw_price)  # type: ignore[arg-type]
            if price_inr <= 0:
                raise ValueError("price_inr must be positive")
            raw_dp = args.get("down_payment_inr")
            tool_payload = calculate_emi_breakdown(
                price_inr=price_inr,
                down_payment_inr=int(raw_dp) if raw_dp is not None else None,
                annual_rate_pct=float(args.get("annual_rate_pct", 9.75)),
                tenure_months=int(args.get("tenure_months", 60)),
            )
        except (TypeError, ValueError) as exc:
            tool_payload = {"error": f"Invalid calculate_emi_estimate args: {exc}"}
    elif name == "suggest_similar_cars":
        listing_ref = str(args.get("listing_ref") or "").strip()
        if not listing_ref:
            tool_payload = {"error": "Missing required listing_ref"}
        else:
            had_search = True
            sse_events.append(_sse("status", {"message": "Finding similar alternatives..."}))
            sim = suggest_similar(conn, listing_ref, same_city=bool(args.get("same_city", False)))
            if sim:
                latest_candidates = sim
                last_shown_refs = [c["ref"] for c in sim]
                sse_events.append(_sse("candidates", {"items": sim}))
            tool_payload = {"similar_cars": [_compact_car(c, i) for i, c in enumerate(sim)]}
    elif name == "ask_user_questions":
        questions = _normalize_questions(args.get("questions"))
        if not questions:
            tool_payload = {"error": "Provide 1-3 questions each with at least 2 options."}
        else:
            sse_events.append(_sse("status", {"message": "Preparing quick follow-up options..."}))
            sse_events.append(_sse("questions", {"items": questions}))
            tool_payload = {"status": "presented_to_user", "question_count": len(questions)}
    else:
        tool_payload = {"error": f"Unknown tool: {name}"}

    return tool_payload, sse_events, active_filters, last_shown_refs, latest_candidates, had_search


def _parse_sse_event(ev: str) -> tuple[str, dict[str, Any]]:
    event_name = "message"
    data_payload: dict[str, Any] = {}
    for line in ev.splitlines():
        if line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            try:
                parsed = json.loads(line[5:].strip())
                if isinstance(parsed, dict):
                    data_payload = parsed
            except json.JSONDecodeError:
                pass
    return event_name, data_payload


def _run_with_conn(
    conn: DbConnection | None,
    conn_factory: Callable[[], DbConnection] | None,
    fn: Callable[..., Any],
    *args: Any,
    **kwargs: Any,
) -> Any:
    if conn is not None:
        return fn(conn, *args, **kwargs)
    if conn_factory is None:
        raise ValueError("Either conn or conn_factory must be provided")
    c = conn_factory()
    try:
        return fn(c, *args, **kwargs)
    finally:
        c.close()


def _init_chat_turn(
    conn: DbConnection,
    *,
    session_id: str | None,
    user_message: str,
    ui_filters: dict[str, Any] | None,
    focused_ref: str | None,
) -> dict[str, Any]:
    session = get_or_create_session(conn, session_id)
    sid = session["session_id"]

    raw_filters = ui_filters if ui_filters is not None else session["filters"]
    try:
        active_filters = SearchFilters.model_validate(raw_filters)
    except ValidationError:
        active_filters = SearchFilters()
    last_shown_refs: list[str] = list(session["last_shown_refs"])
    shortlist_refs: list[str] = list(session.get("shortlist_refs") or [])
    focused_context = ""
    if focused_ref:
        clean_ref = focused_ref.strip()
        if clean_ref:
            if clean_ref not in last_shown_refs:
                last_shown_refs = [clean_ref, *last_shown_refs][:24]
            focused_details = get_car_details(conn, [clean_ref])
            if focused_details:
                fc = focused_details[0]
                focused_context = (
                    f"\nfocused_car={json.dumps({'ref': fc['ref'], 'title': fc['title'], 'source': fc.get('source'), 'url': fc.get('url'), 'price_inr': fc.get('price_inr'), 'year': fc.get('year'), 'kms': fc.get('kms'), 'fuel_type': fc.get('fuel_type'), 'transmission': fc.get('transmission'), 'city': fc.get('city'), 'location': fc.get('location'), 'seller_type': 'National Hub' if fc.get('dealer_type') == 'aggregator' else 'Local Showroom'}, ensure_ascii=False)}"
                )

    history = get_messages(conn, sid, _HISTORY_LIMIT)
    history_title = derive_history_title(conn, sid, user_message)
    append_message(conn, sid, "user", user_message)
    record_history_entry(
        conn,
        session_id=sid,
        title=history_title,
        turn_id=f"u-{uuid.uuid4().hex[:12]}",
        role="user",
        content=user_message,
        filters=active_filters.model_dump(),
    )
    return {
        "sid": sid,
        "active_filters": active_filters,
        "last_shown_refs": last_shown_refs,
        "shortlist_refs": shortlist_refs,
        "focused_context": focused_context,
        "history": history,
        "history_title": history_title,
    }


def _persist_chat_turn(
    conn: DbConnection,
    *,
    sid: str,
    history_title: str,
    active_filters: SearchFilters,
    last_shown_refs: list[str],
    final_text: str,
    latest_candidates: list[dict[str, Any]],
    latest_total_matches: int | None,
    latest_ambiguity: list[dict[str, Any]],
    latest_questions: list[dict[str, Any]],
    suggestions_items: list[str],
    tool_log: list[dict[str, Any]] | None = None,
    grounded_cars: list[dict[str, Any]] | None = None,
) -> None:
    save_session_state(
        conn,
        sid,
        active_filters.model_dump(),
        last_shown_refs=last_shown_refs,
    )
    msg_meta: dict[str, Any] = {"refs": last_shown_refs[:24]}
    if tool_log:
        msg_meta["tools_used"] = tool_log[:12]
    if grounded_cars:
        msg_meta["grounded_cars"] = grounded_cars[:24]
    append_message(
        conn,
        sid,
        "assistant",
        final_text,
        meta=msg_meta,
    )
    record_history_entry(
        conn,
        session_id=sid,
        title=history_title,
        turn_id=f"a-{uuid.uuid4().hex[:12]}",
        role="assistant",
        content=final_text,
        candidates=latest_candidates[:8],
        total_matches=latest_total_matches,
        ambiguity=latest_ambiguity,
        questions=latest_questions,
        suggestions=suggestions_items,
        filters=active_filters.model_dump(),
    )


async def stream_chat(
    *,
    conn: DbConnection | None = None,
    conn_factory: Callable[[], DbConnection] | None = None,
    gateway: GatewayClient,
    session_id: str | None,
    user_message: str,
    ui_filters: dict[str, Any] | None = None,
    focused_ref: str | None = None,
    api_key: str | None = None,
) -> AsyncIterator[str]:
    trace_id = str(uuid.uuid4())
    ctx = await asyncio.to_thread(
        _run_with_conn,
        conn,
        conn_factory,
        _init_chat_turn,
        session_id=session_id,
        user_message=user_message,
        ui_filters=ui_filters,
        focused_ref=focused_ref,
    )
    sid: str = ctx["sid"]
    active_filters: SearchFilters = ctx["active_filters"]
    last_shown_refs: list[str] = ctx["last_shown_refs"]
    shortlist_refs: list[str] = ctx["shortlist_refs"]
    focused_context: str = ctx["focused_context"]
    history: list[dict[str, Any]] = ctx["history"]
    history_title: str = ctx["history_title"]

    yield _sse("session", {"session_id": sid, "trace_id": trace_id})
    yield _sse("status", {"message": "Mulling over your request..."})

    shortlist_ctx = f"\nshortlist_refs={json.dumps(shortlist_refs[:20])}" if shortlist_refs else ""
    state_context = (
        f"[SESSION CONTEXT]\n"
        f"active_filters={json.dumps(active_filters.model_dump(exclude_defaults=True), ensure_ascii=False)}\n"
        f"last_shown_refs={json.dumps([{'rank': i+1, 'ref': r} for i, r in enumerate(last_shown_refs[:24])])}"
        f"{shortlist_ctx}"
        f"{focused_context}"
    )

    use_native_tools = bool(getattr(gateway, "_use_anthropic", lambda _k=None: False)(api_key))
    sys_prompt = f"{SYSTEM_PROMPT}\n\n{state_context}" if use_native_tools else f"{SYSTEM_PROMPT}{_JSON_PROTOCOL_SUFFIX}\n\n{state_context}"

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_prompt},
        *_format_history(history),
        {"role": "user", "content": user_message},
    ]

    latest_candidates: list[dict[str, Any]] = []
    latest_total_matches: int | None = None
    latest_ambiguity: list[dict[str, Any]] = []
    latest_questions: list[dict[str, Any]] = []
    tool_log: list[dict[str, Any]] = []
    grounded_by_ref: dict[str, dict[str, Any]] = {}
    turn_shown_refs: list[str] = []
    had_search = False
    final_text: str | None = None
    streamed_final_live = False
    suggestions_items: list[str] = []

    try:
        for round_idx in range(_MAX_TOOL_ROUNDS):
            if use_native_tools:
                if hasattr(gateway, "stream_anthropic_turn"):
                    streamed_round_chunks: list[str] = []
                    stream_result: dict[str, Any] = {}
                    async for kind, val in gateway.stream_anthropic_turn(
                        messages,
                        tools=TOOLS,
                        max_tokens=4096,
                        api_key=api_key,
                    ):
                        if kind == "text":
                            if not streamed_round_chunks:
                                yield _sse("status", {"message": "Composing recommendation..."})
                            streamed_round_chunks.append(val)
                            yield _sse("delta", {"text": val})
                        elif kind == "done":
                            stream_result = val
                    raw_content = (stream_result.get("content") or "").strip()
                    tool_calls = stream_result.get("tool_calls") or []
                    anthropic_content = stream_result.get("anthropic_content") or raw_content
                    if not tool_calls:
                        final_text = raw_content
                        streamed_final_live = bool(streamed_round_chunks)
                        break
                else:
                    resp = await gateway.chat_completion(
                        messages,
                        tools=TOOLS,
                        max_tokens=4096,
                        task_tag="advisor-tool-step",
                        trace_id=trace_id,
                        api_key=api_key,
                    )
                    choice = (resp.get("choices") or [{}])[0]
                    msg = choice.get("message") or {}
                    raw_content = (msg.get("content") or "").strip()
                    tool_calls = msg.get("tool_calls") or []
                    anthropic_content = resp.get("anthropic_content") or raw_content
                    if not tool_calls:
                        final_text = raw_content
                        break

                messages.append({"role": "assistant", "content": anthropic_content})
                tool_result_blocks: list[dict[str, Any]] = []
                for tc in tool_calls:
                    fn = tc.get("function") or {}
                    t_name = str(fn.get("name") or "")
                    t_args = fn.get("arguments")
                    if isinstance(t_args, str):
                        t_args = _parse_action_json(t_args) or {}
                    if not isinstance(t_args, dict):
                        t_args = {}
                    payload, events, active_filters, last_shown_refs, latest_candidates, did_search = await asyncio.to_thread(
                        _run_with_conn,
                        conn,
                        conn_factory,
                        _execute_tool,
                        t_name,
                        t_args,
                        active_filters,
                        last_shown_refs,
                        latest_candidates,
                    )
                    had_search = had_search or did_search
                    if did_search and last_shown_refs:
                        turn_shown_refs = list(dict.fromkeys([*last_shown_refs, *turn_shown_refs]))[:24]
                    _record_tool_provenance(t_name, t_args, payload, tool_log, grounded_by_ref)
                    for ev in events:
                        ev_name, ev_data = _parse_sse_event(ev)
                        if ev_name == "state" and "total_matches" in ev_data:
                            latest_total_matches = int(ev_data["total_matches"])
                        elif ev_name == "ambiguity":
                            latest_ambiguity = list(ev_data.get("flags") or [])
                        elif ev_name == "questions":
                            latest_questions = list(ev_data.get("items") or [])
                        yield ev
                    tool_result_blocks.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": tc.get("id") or "tool_0",
                            "content": json.dumps(payload, ensure_ascii=False),
                        }
                    )
                messages.append({"role": "user", "content": tool_result_blocks})
            else:
                resp = await gateway.chat_completion(
                    messages,
                    response_format={"type": "json_object"},
                    max_tokens=4096,
                    task_tag="advisor-tool-step",
                    trace_id=trace_id,
                    api_key=api_key,
                )
                choice = (resp.get("choices") or [{}])[0]
                msg = choice.get("message") or {}
                raw_content = (msg.get("content") or "").strip()
                action_obj = _parse_action_json(raw_content)
                if action_obj is None:
                    final_text = raw_content
                    break

                name = action_obj.get("action")
                args = action_obj.get("args")
                if not isinstance(args, dict):
                    args = {}
                if name == "final_answer" or not name:
                    final_text = str(action_obj.get("reply") or raw_content)
                    break

                messages.append({"role": "assistant", "content": raw_content})
                payload, events, active_filters, last_shown_refs, latest_candidates, did_search = await asyncio.to_thread(
                    _run_with_conn,
                    conn,
                    conn_factory,
                    _execute_tool,
                    str(name),
                    args,
                    active_filters,
                    last_shown_refs,
                    latest_candidates,
                )
                had_search = had_search or did_search
                if did_search and last_shown_refs:
                    turn_shown_refs = list(dict.fromkeys([*last_shown_refs, *turn_shown_refs]))[:24]
                _record_tool_provenance(str(name), args, payload, tool_log, grounded_by_ref)
                for ev in events:
                    ev_name, ev_data = _parse_sse_event(ev)
                    if ev_name == "state" and "total_matches" in ev_data:
                        latest_total_matches = int(ev_data["total_matches"])
                    elif ev_name == "ambiguity":
                        latest_ambiguity = list(ev_data.get("flags") or [])
                    elif ev_name == "questions":
                        latest_questions = list(ev_data.get("items") or [])
                    yield ev

                next_hint = (
                    "Respond with another tool action or `final_answer` JSON."
                    if round_idx < _MAX_TOOL_ROUNDS - 1
                    else "Tool budget reached; synthesize your answer now."
                )
                messages.append(
                    {
                        "role": "user",
                        "content": f"[TOOL RESULT for {name}]\n{json.dumps(payload, ensure_ascii=False)}\n\n{next_hint}",
                    }
                )

        if turn_shown_refs:
            last_shown_refs = turn_shown_refs

        if final_text is None:
            yield _sse("status", {"message": "Composing recommendation..."})
            messages.append(
                {
                    "role": "user",
                    "content": "Respond now in clean, scannable Markdown (NOT JSON). Use a concise Markdown table for 3+ cars and bold key figures.",
                }
            )
            buf: list[str] = []
            stream_kwargs: dict[str, Any] = {
                "max_tokens": 4096,
                "task_tag": "advisor-final-stream",
                "trace_id": trace_id,
                "api_key": api_key,
            }
            if use_native_tools:
                stream_kwargs["tools"] = TOOLS
            async for chunk in gateway.stream_chat_completion(
                messages,
                **stream_kwargs,
            ):
                buf.append(chunk)
                yield _sse("delta", {"text": chunk})
            final_text = "".join(buf)
        elif not streamed_final_live:
            if not final_text.strip():
                if latest_questions:
                    final_text = "Pick your preferred options below to narrow down the shortlist."
                elif latest_candidates:
                    final_text = f"Here are the top matching options ({len(latest_candidates)} shown)."
            yield _sse("status", {"message": "Composing recommendation..."})
            if final_text:
                yield _sse("delta", {"text": final_text})

        suggestions_items = _build_followup_suggestions(active_filters, latest_candidates, had_search=had_search)
        await asyncio.to_thread(
            _run_with_conn,
            conn,
            conn_factory,
            _persist_chat_turn,
            sid=sid,
            history_title=history_title,
            active_filters=active_filters,
            last_shown_refs=last_shown_refs,
            final_text=final_text,
            latest_candidates=latest_candidates,
            latest_total_matches=latest_total_matches,
            latest_ambiguity=latest_ambiguity,
            latest_questions=latest_questions,
            suggestions_items=suggestions_items,
            tool_log=tool_log,
            grounded_cars=list(grounded_by_ref.values()),
        )
    except Exception:
        logger.exception("Advisor stream failed for session=%s trace=%s", sid, trace_id)
        suggestions_items = _build_followup_suggestions(active_filters, latest_candidates, had_search=had_search)
        err_reply = "Sorry, I hit a temporary issue talking to the advisor service. Please try again."
        yield _sse("delta", {"text": err_reply})
        try:
            await asyncio.to_thread(
                _run_with_conn,
                conn,
                conn_factory,
                _persist_chat_turn,
                sid=sid,
                history_title=history_title,
                active_filters=active_filters,
                last_shown_refs=last_shown_refs,
                final_text=err_reply,
                latest_candidates=latest_candidates,
                latest_total_matches=latest_total_matches,
                latest_ambiguity=latest_ambiguity,
                latest_questions=latest_questions,
                suggestions_items=suggestions_items,
                tool_log=tool_log,
                grounded_cars=list(grounded_by_ref.values()),
            )
        except Exception:
            logger.exception("Failed to record error turn for session=%s", sid)

    yield _sse(
        "suggestions",
        {"items": suggestions_items},
    )
    yield _sse("done", {"session_id": sid, "trace_id": trace_id})
