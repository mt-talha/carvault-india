"use client";

import React, { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Search, SlidersHorizontal, X } from "lucide-react";
import { CarCard } from "@/components/CarCard";
import { titleCase } from "@/lib/format";
import { CarCard as CarCardType, EMPTY_FILTERS, Facets, SearchFilters } from "@/types/car";

interface FilterPill {
  label: string;
  clear: () => void;
}

interface CatalogDrawerProps {
  open: boolean;
  onClose: () => void;
  cars: CarCardType[];
  totalMatches: number;
  facets: Facets;
  loadingGrid: boolean;
  filters: SearchFilters;
  searchDraft: string;
  onSearchDraftChange: (val: string) => void;
  pills: FilterPill[];
  page: number;
  pageSize: number;
  hasChatTurns: boolean;
  compareRefs: string[];
  shortlistRefs: string[];
  onApplyFilters: (next: SearchFilters, nextPage?: number) => void;
  onChangePage: (nextPage: number) => void;
  onToggleCompare: (car: CarCardType) => void;
  onToggleSave: (car: CarCardType) => void;
  onInspectCar: (car: CarCardType) => void;
}

/**
 * Slide-over Showroom Catalog drawer with collapsible mobile filter strip and paginated grid.
 */
export function CatalogDrawer({
  open,
  onClose,
  cars,
  totalMatches,
  facets,
  loadingGrid,
  filters,
  searchDraft,
  onSearchDraftChange,
  pills,
  page,
  pageSize,
  hasChatTurns,
  compareRefs,
  shortlistRefs,
  onApplyFilters,
  onChangePage,
  onToggleCompare,
  onToggleSave,
  onInspectCar,
}: CatalogDrawerProps) {
  const [mobileFiltersOpen, setMobileFiltersOpen] = useState(false);
  const gridScrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const totalPages = Math.max(1, Math.ceil(totalMatches / pageSize));

  const handlePageChange = (nextPage: number) => {
    onChangePage(nextPage);
    gridScrollRef.current?.scrollTo({ top: 0, behavior: "smooth" });
  };

  return (
    <div
      className="drawer-backdrop"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Verified Showroom Catalog"
      style={{ zIndex: 40 }}
    >
      <div className="drawer-panel drawer-panel-catalog" onClick={(e) => e.stopPropagation()}>
        {/* Drawer Header */}
        <div className="drawer-header">
          <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0, flexWrap: "wrap" }}>
            <span style={{ fontSize: 16, fontWeight: 700 }}>Verified Showroom Catalog</span>
            <span
              className="mono"
              style={{
                fontSize: 12,
                color: "var(--ink-secondary)",
                background: "var(--bg)",
                padding: "2px 8px",
                borderRadius: 5,
                border: "1px solid var(--border)",
              }}
            >
              {totalMatches.toLocaleString("en-IN")} cars
            </span>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close catalog">
            <X size={16} />
          </button>
        </div>

        {/* Filter Strip */}
        <div className="catalog-filter-bar">
          {/* Mobile Compact Filter Toggle Bar */}
          <div className="catalog-mobile-bar">
            <button
              type="button"
              onClick={() => setMobileFiltersOpen((v) => !v)}
              aria-expanded={mobileFiltersOpen}
              style={{
                flex: 1,
                padding: "8px 12px",
                borderRadius: 8,
                border: mobileFiltersOpen || pills.length > 0 ? "1px solid var(--accent)" : "1px solid var(--border-strong)",
                background: mobileFiltersOpen || pills.length > 0 ? "var(--accent-soft)" : "var(--bg)",
                color: mobileFiltersOpen || pills.length > 0 ? "var(--accent)" : "var(--ink)",
                fontSize: 13.5,
                fontWeight: 600,
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 8,
              }}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <SlidersHorizontal size={14} />
                {mobileFiltersOpen ? "Hide Filters" : `Filters${pills.length > 0 ? ` (${pills.length})` : ""}`}
              </span>
              <span className="mono" style={{ fontSize: 12 }}>
                {mobileFiltersOpen ? "▲" : "▼"}
              </span>
            </button>
          </div>

          <div className={`catalog-filter-controls ${mobileFiltersOpen ? "" : "is-collapsed-mobile"}`}>
            <form
              className="catalog-search-form"
              onSubmit={(e) => {
                e.preventDefault();
                const q = searchDraft.trim();
                onApplyFilters({ ...filters, text_query: q || null });
              }}
            >
              <Search size={14} color="#5c6370" style={{ flexShrink: 0 }} />
              <input
                type="text"
                value={searchDraft}
                onChange={(e) => onSearchDraftChange(e.target.value)}
                placeholder="Search car name (e.g. Swift, X5)…"
                style={{
                  border: "none",
                  outline: "none",
                  background: "transparent",
                  padding: "6px 7px",
                  fontSize: 13.5,
                  width: "100%",
                  color: "var(--ink)",
                  minWidth: 0,
                }}
              />
              {searchDraft && (
                <button
                  type="button"
                  aria-label="Clear search"
                  onClick={() => {
                    onSearchDraftChange("");
                    if (filters.text_query) onApplyFilters({ ...filters, text_query: null });
                  }}
                  style={{ background: "transparent", border: "none", cursor: "pointer", padding: 4, color: "#5c6370" }}
                >
                  <X size={13} />
                </button>
              )}
            </form>

            <SlidersHorizontal size={14} color="#5c6370" className="header-sync-pill" style={{ border: "none", background: "transparent", padding: 0 }} />

            <select
              className="catalog-filter-select"
              aria-label="Make"
              value={filters.makes[0] || ""}
              onChange={(e) =>
                onApplyFilters({ ...filters, makes: e.target.value ? [e.target.value] : [] })
              }
            >
              <option value="">All Makes</option>
              {(facets.makes || []).map((m) => (
                <option key={m.value} value={m.value}>
                  {m.value} ({m.count})
                </option>
              ))}
            </select>

            <select
              className="catalog-filter-select"
              aria-label="Body type"
              value={filters.body_types[0] || ""}
              onChange={(e) =>
                onApplyFilters({ ...filters, body_types: e.target.value ? [e.target.value] : [] })
              }
            >
              <option value="">All Body Types</option>
              {(facets.body_types || []).map((b) => (
                <option key={b.value} value={b.value}>
                  {titleCase(b.value)} ({b.count})
                </option>
              ))}
            </select>

            <select
              className="catalog-filter-select"
              aria-label="Fuel type"
              value={filters.fuels[0] || ""}
              onChange={(e) =>
                onApplyFilters({ ...filters, fuels: e.target.value ? [e.target.value] : [] })
              }
            >
              <option value="">All Fuels</option>
              {(facets.fuels || []).map((f) => (
                <option key={f.value} value={f.value}>
                  {titleCase(f.value)} ({f.count})
                </option>
              ))}
            </select>

            <select
              className="catalog-filter-select"
              aria-label="Gearbox"
              value={filters.transmissions[0] || ""}
              onChange={(e) =>
                onApplyFilters({ ...filters, transmissions: e.target.value ? [e.target.value] : [] })
              }
            >
              <option value="">All Gearboxes</option>
              <option value="automatic">Automatic</option>
              <option value="manual">Manual</option>
            </select>

            <select
              className="catalog-filter-select"
              aria-label="City"
              value={filters.cities[0] || ""}
              onChange={(e) =>
                onApplyFilters({ ...filters, cities: e.target.value ? [e.target.value] : [], metros: [] })
              }
            >
              <option value="">All Cities</option>
              {(facets.cities || []).map((c) => (
                <option key={c.value} value={c.value}>
                  {titleCase(c.value)} ({c.count})
                </option>
              ))}
            </select>

            <select
              className="catalog-filter-select"
              aria-label="Max budget"
              value={filters.max_price_inr ?? ""}
              onChange={(e) =>
                onApplyFilters({
                  ...filters,
                  max_price_inr: e.target.value ? Number(e.target.value) : null,
                })
              }
            >
              <option value="">Any Budget</option>
              <option value="500000">Under ₹5L</option>
              <option value="800000">Under ₹8L</option>
              <option value="1200000">Under ₹12L</option>
              <option value="1800000">Under ₹18L</option>
              <option value="3000000">Under ₹30L</option>
              <option value="6000000">Under ₹60L</option>
            </select>

            <select
              className="catalog-filter-select"
              aria-label="Minimum year"
              value={filters.min_year ?? ""}
              onChange={(e) =>
                onApplyFilters({
                  ...filters,
                  min_year: e.target.value ? Number(e.target.value) : null,
                })
              }
            >
              <option value="">Any Year</option>
              <option value="2023">2023+</option>
              <option value="2021">2021+</option>
              <option value="2019">2019+</option>
              <option value="2016">2016+</option>
            </select>

            <select
              className="catalog-filter-select"
              aria-label="Maximum kilometers"
              value={filters.max_kms ?? ""}
              onChange={(e) =>
                onApplyFilters({
                  ...filters,
                  max_kms: e.target.value ? Number(e.target.value) : null,
                })
              }
            >
              <option value="">Any Kms</option>
              <option value="20000">≤ 20,000 km</option>
              <option value="40000">≤ 40,000 km</option>
              <option value="70000">≤ 70,000 km</option>
            </select>

            <select
              className="catalog-filter-select"
              aria-label="Seller type"
              value={filters.dealer_types[0] || ""}
              onChange={(e) =>
                onApplyFilters({ ...filters, dealer_types: e.target.value ? [e.target.value] : [] })
              }
            >
              <option value="">All Sellers</option>
              <option value="local">Local Showrooms Only</option>
              <option value="aggregator">National Hubs Only</option>
            </select>

            <button
              type="button"
              onClick={() => onApplyFilters({ ...filters, certified_only: !filters.certified_only })}
              style={{
                padding: "6px 10px",
                borderRadius: 7,
                border: filters.certified_only ? "1px solid var(--green)" : "1px solid var(--border-strong)",
                background: filters.certified_only ? "var(--green-soft)" : "var(--bg)",
                color: filters.certified_only ? "var(--green)" : "var(--ink)",
                fontSize: 12.5,
                fontWeight: 600,
                cursor: "pointer",
              }}
            >
              Certified
            </button>

            <button
              type="button"
              onClick={() => onApplyFilters({ ...filters, has_price_drop_only: !filters.has_price_drop_only })}
              style={{
                padding: "6px 10px",
                borderRadius: 7,
                border: filters.has_price_drop_only ? "1px solid var(--accent)" : "1px solid var(--border-strong)",
                background: filters.has_price_drop_only ? "var(--accent-soft)" : "var(--bg)",
                color: filters.has_price_drop_only ? "var(--accent)" : "var(--ink)",
                fontSize: 12.5,
                fontWeight: 600,
                cursor: "pointer",
              }}
            >
              Price Drops
            </button>

            <button
              type="button"
              onClick={() => onApplyFilters({ ...filters, great_deals_only: !filters.great_deals_only })}
              style={{
                padding: "6px 10px",
                borderRadius: 7,
                border: filters.great_deals_only ? "1px solid var(--green)" : "1px solid var(--border-strong)",
                background: filters.great_deals_only ? "var(--green-soft)" : "var(--bg)",
                color: filters.great_deals_only ? "var(--green)" : "var(--ink)",
                fontSize: 12.5,
                fontWeight: 600,
                cursor: "pointer",
              }}
            >
              Great Deals
            </button>

            <select
              className="catalog-sort-select"
              aria-label="Sort by"
              value={filters.sort_by}
              onChange={(e) => onApplyFilters({ ...filters, sort_by: e.target.value })}
            >
              <option value="relevance">Sort: Best Match</option>
              <option value="deal_desc">Best Value vs Market</option>
              <option value="price_asc">Price: Low to High</option>
              <option value="price_desc">Price: High to Low</option>
              <option value="kms_asc">Lowest Kms</option>
              <option value="year_desc">Newest Year</option>
              <option value="efficiency_desc">Best Mileage (ARAI)</option>
              <option value="user_efficiency_desc">Best Mileage (User-Reported)</option>
              <option value="savings_desc">Biggest Price Drop</option>
            </select>
          </div>

          {pills.length > 0 && (
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
              {pills.map((pill) => (
                <button
                  key={pill.label}
                  type="button"
                  onClick={pill.clear}
                  style={{
                    padding: "3px 8px",
                    borderRadius: 999,
                    border: "1px solid var(--accent)",
                    background: "var(--accent-soft)",
                    color: "var(--accent)",
                    fontSize: 11.5,
                    fontWeight: 600,
                    cursor: "pointer",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 4,
                  }}
                >
                  {pill.label}
                  <X size={11} />
                </button>
              ))}
              <button
                type="button"
                onClick={() => {
                  onSearchDraftChange("");
                  onApplyFilters(EMPTY_FILTERS);
                }}
                style={{
                  background: "transparent",
                  border: "none",
                  fontSize: 11.5,
                  color: "var(--ink-secondary)",
                  cursor: "pointer",
                  textDecoration: "underline",
                }}
              >
                Clear all
              </button>
            </div>
          )}
        </div>

        {/* Drawer Grid */}
        <div ref={gridScrollRef} className="drawer-body">
          {loadingGrid ? (
            <div className="catalog-grid">
              {Array.from({ length: 6 }).map((_, i) => (
                <div
                  key={i}
                  style={{
                    background: "var(--surface)",
                    border: "1px solid var(--border)",
                    borderRadius: 12,
                    overflow: "hidden",
                  }}
                >
                  <div style={{ aspectRatio: "16 / 10", background: "#ebe8e0" }} />
                  <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
                    <div style={{ height: 16, width: "75%", background: "#ebe8e0", borderRadius: 4 }} />
                    <div style={{ height: 20, width: "45%", background: "#ebe8e0", borderRadius: 4 }} />
                    <div style={{ height: 14, width: "90%", background: "#f2efe8", borderRadius: 4 }} />
                  </div>
                </div>
              ))}
            </div>
          ) : cars.length === 0 ? (
            <div
              style={{
                background: "var(--surface)",
                border: "1px solid var(--border)",
                borderRadius: 10,
                padding: 28,
                textAlign: "center",
              }}
            >
              <div style={{ fontWeight: 700, fontSize: 15 }}>No exact matches for the current filters</div>
              <div style={{ fontSize: 13, color: "var(--ink-secondary)", marginTop: 6 }}>
                Ask CarVault Advisor or clear a filter pill above.
              </div>
            </div>
          ) : (
            <>
              <div className="catalog-grid">
                {cars.map((car, idx) => (
                  <CarCard
                    key={car.ref}
                    car={car}
                    rankIndex={hasChatTurns ? (page - 1) * pageSize + idx : undefined}
                    isCompared={compareRefs.includes(car.ref)}
                    isSaved={shortlistRefs.includes(car.ref)}
                    onToggleCompare={onToggleCompare}
                    onToggleSave={onToggleSave}
                    onInspect={onInspectCar}
                  />
                ))}
              </div>

              {totalMatches > pageSize && (
                <div
                  style={{
                    marginTop: 18,
                    paddingTop: 14,
                    borderTop: "1px solid var(--border)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    flexWrap: "wrap",
                    gap: 10,
                    fontSize: 13,
                    color: "var(--ink-secondary)",
                  }}
                >
                  <span className="mono">
                    Showing {((page - 1) * pageSize + 1).toLocaleString("en-IN")}–
                    {Math.min(page * pageSize, totalMatches).toLocaleString("en-IN")} of{" "}
                    {totalMatches.toLocaleString("en-IN")}
                  </span>
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <button
                      type="button"
                      disabled={page <= 1}
                      onClick={() => handlePageChange(page - 1)}
                      style={{
                        padding: "6px 10px",
                        borderRadius: 7,
                        border: "1px solid var(--border-strong)",
                        background: "var(--surface)",
                        color: "var(--ink)",
                        cursor: page <= 1 ? "not-allowed" : "pointer",
                        opacity: page <= 1 ? 0.45 : 1,
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 4,
                        fontSize: 12.5,
                        fontWeight: 600,
                      }}
                    >
                      <ChevronLeft size={14} /> Prev
                    </button>
                    <span className="mono" style={{ padding: "0 8px", fontWeight: 600, color: "var(--ink)" }}>
                      Page {page} / {totalPages}
                    </span>
                    <button
                      type="button"
                      disabled={page >= totalPages}
                      onClick={() => handlePageChange(page + 1)}
                      style={{
                        padding: "6px 10px",
                        borderRadius: 7,
                        border: "1px solid var(--border-strong)",
                        background: "var(--surface)",
                        color: "var(--ink)",
                        cursor: page >= totalPages ? "not-allowed" : "pointer",
                        opacity: page >= totalPages ? 0.45 : 1,
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 4,
                        fontSize: 12.5,
                        fontWeight: 600,
                      }}
                    >
                      Next <ChevronRight size={14} />
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
