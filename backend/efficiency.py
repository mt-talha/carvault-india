"""Canonical fuel-efficiency & EV-range parsing helpers shared across ETL, indexing, and mileage tools."""

from __future__ import annotations

import json
import re
from typing import Any

EV_RANGE_MIN = 100.0
EV_RANGE_MAX = 900.0
CNG_EFF_MIN = 10.0
CNG_EFF_MAX = 45.0
ICE_EFF_MIN = 3.0
ICE_EFF_MAX = 40.0


def sanity_ok(val: Any, unit: str, fuel_norm: str | None) -> float | None:
    """Validate and round an efficiency or EV-range reading against canonical bounds."""
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if fuel_norm == "electric" or unit == "km_range":
        return round(num, 1) if EV_RANGE_MIN <= num <= EV_RANGE_MAX else None
    if fuel_norm == "cng" or unit == "km/kg":
        return round(num, 2) if CNG_EFF_MIN <= num <= CNG_EFF_MAX else None
    return round(num, 2) if ICE_EFF_MIN <= num <= ICE_EFF_MAX else None


def parse_efficiency_text(raw: str | None, fuel_norm: str | None = None) -> tuple[float | None, str | None]:
    """Parse dealer mileage/range strings like '10-11 kmpl', '9.7 km/l', '312 km'."""
    if not raw:
        return None, None
    s = str(raw).strip()
    low = s.lower()
    if low in ("na", "n/a", "not available", "-", "--"):
        return None, None
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", s)]
    if not nums:
        return None, None
    val = (
        round(sum(nums[:2]) / 2, 2)
        if len(nums) >= 2 and ("-" in s or "–" in s or "to" in low)
        else nums[0]
    )

    if fuel_norm == "electric" or ("range" in low and (fuel_norm == "electric" or val > 80)) or (val > 80 and "km" in low):
        checked = sanity_ok(val, "km_range", "electric")
        return (checked, "km_range") if checked is not None else (None, None)
    if fuel_norm == "cng" or "km/kg" in low or "kmkg" in low:
        checked = sanity_ok(val, "km/kg", "cng")
        return (checked, "km/kg") if checked is not None else (None, None)
    if "kmpl" in low or "km/l" in low or fuel_norm in ("petrol", "diesel", "hybrid", None):
        checked = sanity_ok(val, "kmpl", fuel_norm)
        return (checked, "kmpl") if checked is not None else (None, None)
    return None, None


def parse_specs_dual_efficiency(
    specs_json: str | None, fuel_norm: str | None
) -> tuple[float | None, str | None, float | None, str | None]:
    """Return (arai_val, arai_unit, user_val, user_unit) from listing specs_json."""
    if not specs_json or specs_json == "{}":
        return None, None, None, None
    try:
        specs = json.loads(specs_json)
    except Exception:
        return None, None, None, None
    if not isinstance(specs, dict):
        return None, None, None, None

    arai_val: float | None = None
    arai_unit: str | None = None
    user_val: float | None = None
    user_unit: str | None = None

    if fuel_norm == "electric":
        for k in ("Expected Range", "Driving Range", "Range"):
            if specs.get(k):
                v, u = parse_efficiency_text(f"{specs[k]} range", "electric")
                if v is not None:
                    return v, u, None, None
        return None, None, None, None

    if specs.get("ARAI Mileage"):
        arai_val, arai_unit = parse_efficiency_text(str(specs["ARAI Mileage"]), fuel_norm)
    if specs.get("User Reported Mileage"):
        user_val, user_unit = parse_efficiency_text(str(specs["User Reported Mileage"]), fuel_norm)

    if arai_val is None or user_val is None:
        for k, v in specs.items():
            kl = str(k).lower()
            if "mileage" in kl or "milege" in kl or "arai" in kl:
                raw_s = str(v)
                if arai_val is None:
                    m_a = re.search(r"ARAI:\s*([0-9]+(?:\.[0-9]+)?\s*(?:kmpl|km/kg|km/l)?)", raw_s, re.I)
                    if m_a:
                        arai_val, arai_unit = parse_efficiency_text(m_a.group(1), fuel_norm)
                    elif "user reported" not in raw_s.lower() and "carwale tested" not in raw_s.lower():
                        arai_val, arai_unit = parse_efficiency_text(raw_s, fuel_norm)
                if user_val is None:
                    m_u = re.search(r"User\s*Reported:\s*([0-9]+(?:\.[0-9]+)?\s*(?:kmpl|km/kg|km/l)?)", raw_s, re.I)
                    if m_u:
                        user_val, user_unit = parse_efficiency_text(m_u.group(1), fuel_norm)

    return arai_val, arai_unit, user_val, user_unit


def carwale_slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")
    if s in ("maruti-suzuki", "maruti"):
        return "maruti-suzuki"
    if s in ("mg-motors", "morris-garages"):
        return "mg"
    return s


def normalize_carwale_trans(raw: str | None) -> str | None:
    if not raw:
        return None
    low = raw.lower()
    if any(t in low for t in ("auto", "cvt", "dct", "dsg", "amt", "ivt", "tc", "ags", "imt")):
        return "automatic"
    if "manual" in low or "mt" in low:
        return "manual"
    return None


def normalize_carwale_fuel(raw: str | None) -> str | None:
    if not raw:
        return None
    low = raw.lower()
    if "hybrid" in low:
        return "hybrid"
    if "cng" in low:
        return "cng"
    if "electric" in low:
        return "electric"
    if "diesel" in low:
        return "diesel"
    if "petrol" in low:
        return "petrol"
    return None


def parse_carwale_mileage_page(
    html_text: str,
) -> list[tuple[str, str | None, str, float | None, float | None]]:
    """Extract (fuel_norm, trans_norm, unit, arai_val, user_val) tuples from CarWale model mileage HTML."""
    out: list[tuple[str, str | None, str, float | None, float | None]] = []
    idx = html_text.find('"mileageData":')
    if idx == -1:
        return out
    arr_start = html_text.find("[", idx)
    if arr_start == -1:
        return out
    try:
        rows, _ = json.JSONDecoder().raw_decode(html_text, arr_start)
    except Exception:
        return out
    if not isinstance(rows, list):
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        fl = normalize_carwale_fuel(str(row.get("fuelType") or ""))
        if not fl:
            continue
        tr = normalize_carwale_trans(str(row.get("transmission") or ""))
        raw_unit = str(row.get("mileageUnit") or "kmpl").lower()
        if fl == "electric":
            unit = "km_range"
        elif fl == "cng" or "kg" in raw_unit:
            unit = "km/kg"
        else:
            unit = "kmpl"
        arai_v = sanity_ok(row.get("arai"), unit, fl)
        user_v = sanity_ok(row.get("userReportedArai"), unit, fl)
        if arai_v is not None or user_v is not None:
            out.append((fl, tr, unit, arai_v, user_v))
    return out


def parse_spinny_vdp_efficiency(html_text: str, fuel_norm: str | None) -> tuple[float | None, str | None]:
    """Extract Mileage (ARAI) or EV Driving Range from Spinny VDP HTML."""
    m = re.search(
        r'unit:"([^"]+)",display_name:"Mileage \(ARAI\)"[^}]*?value:([0-9]+(?:\.[0-9]+)?)',
        html_text,
    )
    if not m:
        m = re.search(
            r'display_name:"Mileage \(ARAI\)"[^}]*?value:([0-9]+(?:\.[0-9]+)?)',
            html_text,
        )
        if m:
            unit = "km/kg" if fuel_norm == "cng" else "kmpl"
            checked = sanity_ok(m.group(1), unit, fuel_norm)
            if checked is not None:
                return checked, unit
    else:
        raw_unit, raw_val = m.group(1).lower(), m.group(2)
        unit = "km/kg" if ("kg" in raw_unit or fuel_norm == "cng") else "kmpl"
        checked = sanity_ok(raw_val, unit, fuel_norm)
        if checked is not None:
            return checked, unit

    if fuel_norm == "electric":
        m_ev = re.search(
            r'display_name:"(?:Driving Range|Range[^"]*)"[^}]*?value:([0-9]+(?:\.[0-9]+)?)',
            html_text,
            re.I,
        )
        if m_ev:
            checked = sanity_ok(m_ev.group(1), "km_range", "electric")
            if checked is not None:
                return checked, "km_range"

    m_dom = re.search(r"Mileage \(ARAI\).*?(\d+(?:\.\d+)?)\s*(kmpl|km/kg)", html_text, re.S | re.I)
    if m_dom:
        unit = "km/kg" if "kg" in m_dom.group(2).lower() or fuel_norm == "cng" else "kmpl"
        checked = sanity_ok(m_dom.group(1), unit, fuel_norm)
        if checked is not None:
            return checked, unit
    return None, None
