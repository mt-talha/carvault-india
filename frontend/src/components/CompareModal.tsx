"use client";

import React, { useEffect, useState } from "react";
import { X } from "lucide-react";
import { CarDetails } from "@/types/car";
import { dealerLabel, formatEfficiency, formatEmi, formatInrShort, formatKms, ownerLabel, titleCase } from "@/lib/format";

interface Props {
  refs: string[];
  open: boolean;
  onClose: () => void;
}

interface ComparePayload {
  cars: CarDetails[];
  highlights: {
    lowest_price_ref?: string;
    lowest_kms_ref?: string;
    newest_year_ref?: string;
    fewest_owners_ref?: string;
  };
}

export function CompareModal({ refs, open, onClose }: Props) {
  const [data, setData] = useState<ComparePayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetchComparison = React.useCallback(() => {
    if (refs.length === 0) return;
    setLoading(true);
    setError(null);
    fetch("/api/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refs: refs.slice(0, 4) }),
    })
      .then(async (r) => {
        if (!r.ok) {
          throw new Error(`HTTP ${r.status}`);
        }
        return (await r.json()) as ComparePayload;
      })
      .then((d) => setData(d))
      .catch(() => setError("Could not load side-by-side comparison. Please try again."))
      .finally(() => setLoading(false));
  }, [refs]);

  useEffect(() => {
    if (!open || refs.length === 0) return;
    fetchComparison();
  }, [open, refs, fetchComparison]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const cars = data?.cars ?? [];
  const hl = data?.highlights ?? {};

  const rows: Array<{
    label: string;
    render: (c: CarDetails) => string;
    winnerRef?: string;
  }> = [
    { label: "Price", render: (c) => formatInrShort(c.price_inr), winnerRef: hl.lowest_price_ref },
    {
      label: "Market Valuation",
      render: (c) =>
        c.deal_badge
          ? `${c.deal_badge}${c.price_vs_market_pct != null ? ` (${c.price_vs_market_pct > 0 ? "+" : ""}${c.price_vs_market_pct}%)` : ""}${c.cohort_median_inr ? ` · Mkt ${formatInrShort(c.cohort_median_inr)}` : ""}`
          : "—",
    },
    { label: "Est. EMI", render: (c) => formatEmi(c.emi_est_inr) || "—" },
    { label: "Year", render: (c) => String(c.year ?? "—"), winnerRef: hl.newest_year_ref },
    { label: "Odometer", render: (c) => formatKms(c.kms), winnerRef: hl.lowest_kms_ref },
    { label: "Fuel", render: (c) => titleCase(c.fuel_type) },
    {
      label: "ARAI Mileage / Range",
      render: (c) =>
        formatEfficiency(
          c.arai_efficiency_value ?? c.efficiency_value,
          c.arai_efficiency_unit ?? c.efficiency_unit
        ) || "—",
    },
    {
      label: "User-Reported Mileage",
      render: (c) => formatEfficiency(c.user_efficiency_value, c.user_efficiency_unit) || "—",
    },
    { label: "Transmission", render: (c) => c.gearbox_detail || titleCase(c.transmission) },
    { label: "Body Type", render: (c) => titleCase(c.body_type) },
    { label: "Ownership", render: (c) => ownerLabel(c.owner_number, c.ownership), winnerRef: hl.fewest_owners_ref },
    { label: "City", render: (c) => titleCase(c.city) || c.location || "—" },
    { label: "Seller", render: (c) => dealerLabel(c.source, c.dealer_type) },
    { label: "RTO", render: (c) => c.rto || "—" },
    { label: "Insurance", render: (c) => c.insurance_type || "—" },
  ];

  return (
    <div
      className="compare-backdrop"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Side-by-Side Vehicle Comparison"
    >
      <div className="compare-modal" onClick={(e) => e.stopPropagation()}>
        <div
          style={{
            padding: "14px 18px",
            borderBottom: "1px solid var(--border)",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 12,
          }}
        >
          <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Side-by-Side Vehicle Comparison</h2>
          <button
            type="button"
            className="icon-btn"
            onClick={onClose}
            aria-label="Close comparison"
          >
            <X size={16} />
          </button>
        </div>

        <div style={{ overflow: "auto", padding: 18, WebkitOverflowScrolling: "touch" }}>
          {loading ? (
            <div style={{ padding: 24, color: "var(--ink-secondary)", fontSize: 14 }}>Loading comparison…</div>
          ) : error ? (
            <div style={{ padding: 20, display: "flex", flexDirection: "column", gap: 10, alignItems: "flex-start" }}>
              <div style={{ color: "#b71c1c", fontSize: 13.5, fontWeight: 600 }}>{error}</div>
              <button
                type="button"
                onClick={fetchComparison}
                style={{
                  padding: "7px 14px",
                  borderRadius: 8,
                  border: "1px solid var(--border-strong)",
                  background: "var(--surface)",
                  fontSize: 13,
                  fontWeight: 600,
                  cursor: "pointer",
                }}
              >
                Retry
              </button>
            </div>
          ) : cars.length === 0 ? (
            <div style={{ padding: 24, color: "var(--ink-secondary)", fontSize: 14 }}>
              No vehicles selected for comparison.
            </div>
          ) : (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <thead>
                <tr>
                  <th
                    className="compare-sticky-col"
                    style={{
                      textAlign: "left",
                      padding: "8px 10px",
                      borderBottom: "2px solid var(--border)",
                      minWidth: 118,
                      width: 130,
                      color: "var(--ink-secondary)",
                    }}
                  >
                    Spec
                  </th>
                  {cars.map((c) => (
                    <th
                      key={c.ref}
                      style={{
                        textAlign: "left",
                        padding: "8px 10px",
                        borderBottom: "2px solid var(--border)",
                        minWidth: 170,
                      }}
                    >
                      <div style={{ fontWeight: 700, fontSize: 13.5 }}>{c.title}</div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.label}>
                    <td
                      className="compare-sticky-col"
                      style={{
                        padding: "9px 10px",
                        borderBottom: "1px solid var(--border)",
                        color: "var(--ink-secondary)",
                        fontWeight: 600,
                      }}
                    >
                      {row.label}
                    </td>
                    {cars.map((c) => {
                      const isWinner = row.winnerRef === c.ref;
                      return (
                        <td
                          key={c.ref}
                          className="mono"
                          style={{
                            padding: "9px 10px",
                            borderBottom: "1px solid var(--border)",
                            fontWeight: isWinner ? 700 : 500,
                            color: isWinner ? "var(--green)" : "var(--ink)",
                            background: isWinner ? "var(--green-soft)" : "transparent",
                          }}
                        >
                          {row.render(c)}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
