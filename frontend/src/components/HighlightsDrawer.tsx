"use client";

import React, { useEffect } from "react";
import { Flame, TrendingDown, X } from "lucide-react";
import { CarCard } from "@/components/CarCard";
import { CarCard as CarCardType, HighlightsPayload } from "@/types/car";

interface HighlightsDrawerProps {
  open: boolean;
  onClose: () => void;
  tab: "drops" | "deals" | "fresh";
  onTabChange: (tab: "drops" | "deals" | "fresh") => void;
  data: HighlightsPayload | null;
  loading: boolean;
  syncLabel: string;
  compareRefs: string[];
  shortlistRefs: string[];
  onOpenFilteredCatalog: () => void;
  onToggleCompare: (car: CarCardType) => void;
  onToggleSave: (car: CarCardType) => void;
  onInspectCar: (car: CarCardType) => void;
}

/**
 * Slide-over Market Highlights drawer for price drops, cohort deals, and fresh arrivals.
 */
export function HighlightsDrawer({
  open,
  onClose,
  tab,
  onTabChange,
  data,
  loading,
  syncLabel,
  compareRefs,
  shortlistRefs,
  onOpenFilteredCatalog,
  onToggleCompare,
  onToggleSave,
  onInspectCar,
}: HighlightsDrawerProps) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const list =
    tab === "drops"
      ? data?.price_drops || []
      : tab === "deals"
        ? data?.great_deals || []
        : data?.fresh_arrivals || [];

  return (
    <div
      className="drawer-backdrop"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Market Highlights — Deals and Price Drops"
    >
      <aside className="drawer-panel drawer-panel-highlights" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div>
            <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700, display: "flex", alignItems: "center", gap: 7 }}>
              <Flame size={16} color="var(--green)" />
              Market Highlights — Deals & Price Drops
            </h2>
            <div style={{ fontSize: 12, color: "var(--ink-secondary)", marginTop: 2 }}>
              {data
                ? `${data.stats.total_price_drops} price drops · ${data.stats.total_great_deals} Great Deals vs model-year market median · ${syncLabel}`
                : "Cohort-verified market deals & fresh dealer drops"}
            </div>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close highlights">
            <X size={16} />
          </button>
        </div>

        <div
          style={{
            padding: "10px 16px",
            background: "var(--surface)",
            borderBottom: "1px solid var(--border)",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 10,
            flexWrap: "wrap",
          }}
        >
          <div className="highlights-tabs">
            {(
              [
                ["drops", "Biggest Price Drops"],
                ["deals", "Best Cohort Deals"],
                ["fresh", "Fresh Arrivals"],
              ] as const
            ).map(([tabKey, label]) => (
              <button
                key={tabKey}
                type="button"
                onClick={() => onTabChange(tabKey)}
                style={{
                  padding: "6px 12px",
                  borderRadius: 8,
                  border: "none",
                  background: tab === tabKey ? "var(--ink)" : "var(--bg)",
                  color: tab === tabKey ? "#fff" : "var(--ink-secondary)",
                  fontSize: 12.5,
                  fontWeight: 600,
                  cursor: "pointer",
                }}
              >
                {label}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={onOpenFilteredCatalog}
            style={{
              padding: "6px 11px",
              borderRadius: 8,
              border: "1px solid var(--border-strong)",
              background: "var(--surface)",
              color: "var(--ink)",
              fontSize: 12,
              fontWeight: 600,
              cursor: "pointer",
              display: "inline-flex",
              alignItems: "center",
              gap: 5,
            }}
          >
            <TrendingDown size={13} />
            Open Full Filtered Catalog
          </button>
        </div>

        <div className="drawer-body">
          {loading && !data ? (
            <div style={{ padding: 20, fontSize: 13, color: "var(--ink-secondary)" }}>Loading market highlights…</div>
          ) : list.length === 0 ? (
            <div
              style={{
                background: "var(--surface)",
                border: "1px solid var(--border)",
                borderRadius: 12,
                padding: 28,
                textAlign: "center",
                fontSize: 13.5,
                color: "var(--ink-secondary)",
              }}
            >
              No listings currently in this feed. Try another tab or run an inventory sync.
            </div>
          ) : (
            <div className="highlights-grid">
              {list.map((car) => (
                <CarCard
                  key={car.ref}
                  car={car}
                  isCompared={compareRefs.includes(car.ref)}
                  isSaved={shortlistRefs.includes(car.ref)}
                  onToggleCompare={onToggleCompare}
                  onToggleSave={onToggleSave}
                  onInspect={(c) => {
                    onClose();
                    onInspectCar(c);
                  }}
                />
              ))}
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
