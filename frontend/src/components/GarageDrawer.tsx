"use client";

import React, { useEffect } from "react";
import { Bookmark, GitCompareArrows, Sparkles, X } from "lucide-react";
import { CarCard } from "@/components/CarCard";
import { CarCard as CarCardType } from "@/types/car";

interface GarageDrawerProps {
  open: boolean;
  onClose: () => void;
  shortlistRefs: string[];
  shortlistCars: CarCardType[];
  loading: boolean;
  compareRefs: string[];
  onCompareTop: () => void;
  onAskAdvisor: () => void;
  onClear: () => void;
  onToggleCompare: (car: CarCardType) => void;
  onToggleSave: (car: CarCardType) => void;
  onInspectCar: (car: CarCardType) => void;
}

/**
 * Slide-over Saved Garage drawer synced with session shortlist and localStorage.
 */
export function GarageDrawer({
  open,
  onClose,
  shortlistRefs,
  shortlistCars,
  loading,
  compareRefs,
  onCompareTop,
  onAskAdvisor,
  onClear,
  onToggleCompare,
  onToggleSave,
  onInspectCar,
}: GarageDrawerProps) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="drawer-backdrop"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Saved Garage"
    >
      <aside className="drawer-panel drawer-panel-garage" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div>
            <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700, display: "flex", alignItems: "center", gap: 7 }}>
              <Bookmark size={16} color="var(--accent)" />
              Saved Garage ({shortlistRefs.length})
            </h2>
            <div style={{ fontSize: 12, color: "var(--ink-secondary)", marginTop: 2 }}>
              Synced across your showroom & advisor conversations
            </div>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            {shortlistRefs.length >= 2 && (
              <button
                type="button"
                onClick={onCompareTop}
                style={{
                  padding: "6px 10px",
                  borderRadius: 7,
                  border: "1px solid var(--accent)",
                  background: "var(--accent-soft)",
                  color: "var(--accent)",
                  fontSize: 12,
                  fontWeight: 600,
                  cursor: "pointer",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                }}
              >
                <GitCompareArrows size={13} />
                Compare Top {Math.min(4, shortlistRefs.length)}
              </button>
            )}
            {shortlistRefs.length > 0 && (
              <>
                <button
                  type="button"
                  onClick={onAskAdvisor}
                  style={{
                    padding: "6px 10px",
                    borderRadius: 7,
                    border: "1px solid var(--ink)",
                    background: "var(--ink)",
                    color: "#fff",
                    fontSize: 12,
                    fontWeight: 600,
                    cursor: "pointer",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 4,
                  }}
                >
                  <Sparkles size={13} />
                  Ask Advisor
                </button>
                <button
                  type="button"
                  onClick={onClear}
                  style={{
                    padding: "6px 9px",
                    borderRadius: 7,
                    border: "1px solid var(--border-strong)",
                    background: "var(--surface)",
                    color: "var(--ink-secondary)",
                    fontSize: 12,
                    fontWeight: 600,
                    cursor: "pointer",
                  }}
                >
                  Clear
                </button>
              </>
            )}
            <button type="button" className="icon-btn" onClick={onClose} aria-label="Close garage">
              <X size={16} />
            </button>
          </div>
        </div>

        <div className="drawer-body">
          {loading ? (
            <div style={{ padding: 20, fontSize: 13, color: "var(--ink-secondary)" }}>Loading Saved Garage…</div>
          ) : shortlistCars.length === 0 ? (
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
              Your garage is empty. Bookmark any car card from Advisor or Browse Catalog to shortlist and compare later.
            </div>
          ) : (
            <div className="garage-grid">
              {shortlistCars.map((car) => (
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
