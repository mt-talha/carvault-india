"""Deterministic Indian auto loan & EMI calculations."""

from __future__ import annotations


def estimate_monthly_emi(
    price_inr: int,
    down_payment_inr: int | None = None,
    down_payment_pct: float = 0.20,
    annual_rate_pct: float = 9.75,
    tenure_months: int = 60,
) -> int:
    """Compute rounded monthly EMI in INR using standard reducing-balance formula."""
    if price_inr <= 0 or tenure_months <= 0:
        return 0
    dp = down_payment_inr if down_payment_inr is not None else int(round(price_inr * down_payment_pct))
    principal = max(0, price_inr - dp)
    if principal == 0:
        return 0
    monthly_rate = (annual_rate_pct / 100.0) / 12.0
    if monthly_rate <= 0:
        return int(round(principal / tenure_months))
    factor = (1.0 + monthly_rate) ** tenure_months
    emi = principal * monthly_rate * factor / (factor - 1.0)
    return int(round(emi))


def calculate_emi_breakdown(
    price_inr: int,
    down_payment_inr: int | None = None,
    down_payment_pct: float = 0.20,
    annual_rate_pct: float = 9.75,
    tenure_months: int = 60,
) -> dict[str, int | float]:
    """Return full deterministic EMI & total interest breakdown."""
    dp = down_payment_inr if down_payment_inr is not None else int(round(price_inr * down_payment_pct))
    dp = max(0, min(dp, price_inr))
    loan_amount = max(0, price_inr - dp)
    emi = estimate_monthly_emi(
        price_inr=price_inr,
        down_payment_inr=dp,
        annual_rate_pct=annual_rate_pct,
        tenure_months=tenure_months,
    )
    total_payable = emi * tenure_months
    total_interest = max(0, total_payable - loan_amount)
    return {
        "price_inr": price_inr,
        "down_payment_inr": dp,
        "loan_amount_inr": loan_amount,
        "annual_rate_pct": annual_rate_pct,
        "tenure_months": tenure_months,
        "monthly_emi_inr": emi,
        "total_interest_inr": total_interest,
        "total_payable_inr": total_payable + dp,
    }
