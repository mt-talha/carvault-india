"use client";

import React from "react";
import {
  ArrowRight,
  Bookmark,
  Calendar,
  CarFront,
  CheckCircle2,
  Fuel,
  Gauge,
  GitCompareArrows,
  MapPin,
  Settings2,
  TrendingDown,
} from "lucide-react";
import { CarCard as CarCardType } from "@/types/car";
import {
  dealerLabel,
  formatDualEfficiency,
  formatEmi,
  formatInrShort,
  formatKms,
  ownerLabel,
  titleCase,
} from "@/lib/format";

interface Props {
  car: CarCardType;
  rankIndex?: number;
  variant?: "grid" | "horizontal";
  isCompared: boolean;
  isSaved?: boolean;
  onToggleCompare: (car: CarCardType) => void;
  onToggleSave?: (car: CarCardType) => void;
  onInspect: (car: CarCardType) => void;
}

function DealValuationPill({ car, compact = false }: { car: CarCardType; compact?: boolean }) {
  if (!car.deal_badge) return null;
  const bg =
    car.deal_badge === "Great Deal"
      ? "var(--green-soft)"
      : car.deal_badge === "Fair Price"
        ? "#e9f1fc"
        : "var(--amber-soft)";
  const color =
    car.deal_badge === "Great Deal"
      ? "var(--green)"
      : car.deal_badge === "Fair Price"
        ? "#1f4d8c"
        : "var(--amber)";

  return (
    <span
      title={
        car.cohort_median_inr && car.cohort_size
          ? `Cohort median ${formatInrShort(car.cohort_median_inr)} across ${car.cohort_size} similar cars`
          : undefined
      }
      style={{
        fontSize: compact ? 10.5 : 11,
        fontWeight: 700,
        padding: compact ? "1px 6px" : "2px 7px",
        borderRadius: compact ? 4 : 5,
        background: bg,
        color,
      }}
    >
      {car.deal_badge}
      {car.price_vs_market_pct != null
        ? ` (${car.price_vs_market_pct > 0 ? "+" : ""}${car.price_vs_market_pct}%)`
        : ""}
    </span>
  );
}

/**
 * Shared vehicle card supporting both grid cards (drawers/similar) and horizontal inline advisor shortlists.
 */
export function CarCard({
  car,
  rankIndex,
  variant = "grid",
  isCompared,
  isSaved = false,
  onToggleCompare,
  onToggleSave,
  onInspect,
}: Props) {
  const [imgFailed, setImgFailed] = React.useState(false);
  const isLocal = car.dealer_type === "local";
  const isReserved = car.availability === "reserved";
  const hasDrop = (car.savings_inr ?? 0) > 0;

  const handleInspectKey = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onInspect(car);
    }
  };

  if (variant === "horizontal") {
    return (
      <article
        className="inline-car-card inline-car-card-row"
        style={{
          background: "var(--surface)",
          border: isCompared ? "1.5px solid var(--accent)" : "1px solid var(--border)",
          borderRadius: 15,
          padding: 15,
          boxShadow: "0 2px 8px rgba(17, 19, 21, 0.04)",
        }}
      >
        <div
          role="button"
          tabIndex={0}
          aria-label={`Inspect ${car.title}`}
          onClick={() => onInspect(car)}
          onKeyDown={handleInspectKey}
          className="inline-car-thumb"
          style={{
            borderRadius: 11,
            overflow: "hidden",
            background: "#ebe8e0",
            flexShrink: 0,
            cursor: "pointer",
            position: "relative",
          }}
        >
          {car.image_url && !imgFailed ? (
            <img
              src={car.image_url}
              alt={car.title}
              loading="lazy"
              decoding="async"
              onError={() => setImgFailed(true)}
              style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }}
            />
          ) : (
            <div
              style={{
                width: "100%",
                height: "100%",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                color: "#8b877c",
              }}
            >
              <CarFront size={32} />
            </div>
          )}
          {typeof rankIndex === "number" && (
            <span
              className="mono"
              style={{
                position: "absolute",
                top: 8,
                left: 8,
                background: "rgba(17, 19, 21, 0.9)",
                color: "#fff",
                fontSize: 11.5,
                fontWeight: 700,
                padding: "2px 8px",
                borderRadius: 6,
              }}
            >
              #{rankIndex + 1}
            </span>
          )}
          <div
            style={{
              position: "absolute",
              bottom: 8,
              left: 8,
              display: "flex",
              gap: 5,
              flexWrap: "wrap",
            }}
          >
            {hasDrop && (
              <span
                style={{
                  background: "var(--green)",
                  color: "#fff",
                  fontSize: 11,
                  fontWeight: 600,
                  padding: "2px 7px",
                  borderRadius: 5,
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 3,
                }}
              >
                <TrendingDown size={11} />
                Save {formatInrShort(car.savings_inr)}
              </span>
            )}
            {car.is_certified && (
              <span
                style={{
                  background: "var(--green-soft)",
                  color: "var(--green)",
                  fontSize: 11,
                  fontWeight: 600,
                  padding: "2px 7px",
                  borderRadius: 5,
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 3,
                }}
              >
                <CheckCircle2 size={11} />
                Certified
              </span>
            )}
          </div>
        </div>

        <div style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 10 }}>
          <div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
              <h3
                style={{
                  margin: 0,
                  fontSize: 17.5,
                  fontWeight: 700,
                  color: "var(--ink)",
                  lineHeight: 1.3,
                  minWidth: 0,
                }}
              >
                <button
                  type="button"
                  onClick={() => onInspect(car)}
                  style={{
                    all: "unset",
                    cursor: "pointer",
                    display: "inline",
                  }}
                >
                  {car.title}
                </button>
              </h3>
              <div style={{ textAlign: "right", flexShrink: 0 }}>
                <div className="mono" style={{ fontSize: 19, fontWeight: 700, color: "var(--ink)" }}>
                  {formatInrShort(car.price_inr)}
                </div>
                {car.emi_est_inr ? (
                  <div className="mono" style={{ fontSize: 12, fontWeight: 600, color: "var(--accent)" }}>
                    ~{formatEmi(car.emi_est_inr)}
                  </div>
                ) : null}
                {car.deal_badge ? (
                  <div style={{ marginTop: 3 }}>
                    <DealValuationPill car={car} compact />
                  </div>
                ) : null}
              </div>
            </div>

            <div
              style={{
                marginTop: 10,
                display: "flex",
                flexWrap: "wrap",
                gap: 8,
                fontSize: 13,
                color: "var(--ink)",
              }}
            >
              <span
                className="mono"
                style={{
                  background: "var(--bg)",
                  border: "1px solid var(--border)",
                  borderRadius: 7,
                  padding: "4px 9px",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                }}
              >
                <Calendar size={12} color="#5c6370" />
                {car.year ?? "—"}
              </span>
              <span
                className="mono"
                style={{
                  background: "var(--bg)",
                  border: "1px solid var(--border)",
                  borderRadius: 7,
                  padding: "4px 9px",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                }}
              >
                <Gauge size={12} color="#5c6370" />
                {formatKms(car.kms)}
              </span>
              <span
                style={{
                  background: "var(--bg)",
                  border: "1px solid var(--border)",
                  borderRadius: 7,
                  padding: "4px 9px",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                }}
              >
                <Fuel size={12} color="#5c6370" />
                {titleCase(car.fuel_type)}
                {formatDualEfficiency(car) ? ` · ${formatDualEfficiency(car)}` : ""}
              </span>
              <span
                style={{
                  background: "var(--bg)",
                  border: "1px solid var(--border)",
                  borderRadius: 7,
                  padding: "4px 9px",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                }}
              >
                <Settings2 size={12} color="#5c6370" />
                {titleCase(car.transmission)}
              </span>
            </div>
          </div>

          <div className="inline-car-footer">
            <span
              style={{
                fontSize: 12.5,
                fontWeight: 600,
                color: "var(--ink-secondary)",
                display: "inline-flex",
                alignItems: "center",
                gap: 5,
                minWidth: 0,
              }}
            >
              <MapPin size={13} style={{ flexShrink: 0 }} />
              <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
                {dealerLabel(car.source, car.dealer_type)}
                {car.location ? ` · ${car.location}` : car.city ? ` · ${titleCase(car.city)}` : ""}
                {car.owner_number ? ` · ${car.owner_number === 1 ? "1st Owner" : `${car.owner_number} Owners`}` : ""}
              </span>
            </span>

            <div className="inline-car-actions">
              {onToggleSave && (
                <button
                  type="button"
                  onClick={() => onToggleSave(car)}
                  title={isSaved ? "Saved in Garage" : "Save to Garage"}
                  aria-label={isSaved ? "Saved in Garage" : "Save to Garage"}
                  style={{
                    padding: "7px 10px",
                    borderRadius: 8,
                    border: isSaved ? "1px solid var(--accent)" : "1px solid var(--border-strong)",
                    background: isSaved ? "var(--accent-soft)" : "var(--surface)",
                    color: isSaved ? "var(--accent)" : "var(--ink)",
                    fontSize: 12.5,
                    fontWeight: 600,
                    cursor: "pointer",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 4,
                  }}
                >
                  <Bookmark size={13} fill={isSaved ? "currentColor" : "none"} />
                  {isSaved ? "Saved" : "Save"}
                </button>
              )}
              <button
                type="button"
                onClick={() => onToggleCompare(car)}
                style={{
                  padding: "7px 12px",
                  borderRadius: 8,
                  border: isCompared ? "1px solid var(--accent)" : "1px solid var(--border-strong)",
                  background: isCompared ? "var(--accent-soft)" : "var(--surface)",
                  color: isCompared ? "var(--accent)" : "var(--ink)",
                  fontSize: 12.5,
                  fontWeight: 600,
                  cursor: "pointer",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                }}
              >
                <GitCompareArrows size={13} />
                {isCompared ? "Pinned" : "Compare"}
              </button>
              <button
                type="button"
                onClick={() => onInspect(car)}
                style={{
                  padding: "7px 14px",
                  borderRadius: 8,
                  border: "1px solid var(--ink)",
                  background: "var(--ink)",
                  color: "#fff",
                  fontSize: 12.5,
                  fontWeight: 600,
                  cursor: "pointer",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                }}
              >
                Inspect
                <ArrowRight size={13} />
              </button>
            </div>
          </div>
        </div>
      </article>
    );
  }

  return (
    <article
      className="car-card-grid"
      style={{
        background: "var(--surface)",
        border: isCompared ? "1.5px solid var(--accent)" : "1px solid var(--border)",
        borderRadius: 12,
        overflow: "hidden",
        display: "flex",
        flexDirection: "column",
        boxShadow: "0 1px 3px rgba(20, 22, 25, 0.06)",
      }}
    >
      {/* Hero Image */}
      <div
        role="button"
        tabIndex={0}
        aria-label={`Inspect ${car.title}`}
        onClick={() => onInspect(car)}
        onKeyDown={handleInspectKey}
        style={{
          position: "relative",
          aspectRatio: "16 / 10",
          background: "#ebe8e0",
          cursor: "pointer",
          overflow: "hidden",
        }}
      >
        {car.image_url && !imgFailed ? (
          <img
            src={car.image_url}
            alt={car.title}
            loading="lazy"
            decoding="async"
            onError={() => setImgFailed(true)}
            style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }}
          />
        ) : (
          <div
            style={{
              width: "100%",
              height: "100%",
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              color: "#8b877c",
              gap: 6,
            }}
          >
            <CarFront size={34} strokeWidth={1.5} />
            <span style={{ fontSize: 11, fontWeight: 500 }}>No dealer photo</span>
          </div>
        )}

        {/* Top-left rank + dealer badge */}
        <div
          style={{
            position: "absolute",
            top: 8,
            left: 8,
            display: "flex",
            gap: 5,
            alignItems: "center",
            flexWrap: "wrap",
          }}
        >
          {typeof rankIndex === "number" && (
            <span
              className="mono"
              style={{
                background: "#141619",
                color: "#fff",
                fontSize: 11,
                fontWeight: 600,
                padding: "2px 6px",
                borderRadius: 4,
              }}
            >
              #{rankIndex + 1}
            </span>
          )}
          <span
            style={{
              background: isLocal ? "rgba(20, 22, 25, 0.86)" : "rgba(255, 255, 255, 0.94)",
              color: isLocal ? "#fff" : "#141619",
              fontSize: 11,
              fontWeight: 600,
              padding: "2px 7px",
              borderRadius: 4,
              border: isLocal ? "none" : "1px solid var(--border)",
            }}
          >
            {dealerLabel(car.source, car.dealer_type)}
          </span>
        </div>

        {/* Top-right Save to Garage */}
        {onToggleSave && (
          <button
            type="button"
            className="car-save-fab"
            onClick={(e) => {
              e.stopPropagation();
              onToggleSave(car);
            }}
            title={isSaved ? "Remove from Saved Garage" : "Save to Garage"}
            aria-label={isSaved ? "Remove from Saved Garage" : "Save to Garage"}
            style={{
              border: isSaved ? "1px solid var(--accent)" : "1px solid rgba(255,255,255,0.65)",
              background: isSaved ? "var(--accent)" : "rgba(20, 22, 25, 0.62)",
            }}
          >
            <Bookmark size={14} fill={isSaved ? "currentColor" : "none"} />
          </button>
        )}

        {/* Bottom-left badges */}
        <div
          style={{
            position: "absolute",
            bottom: 8,
            left: 8,
            display: "flex",
            gap: 5,
            flexWrap: "wrap",
          }}
        >
          {hasDrop && (
            <span
              style={{
                background: "var(--green)",
                color: "#fff",
                fontSize: 11,
                fontWeight: 600,
                padding: "2px 7px",
                borderRadius: 4,
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
              }}
            >
              <TrendingDown size={12} />
              Save {formatInrShort(car.savings_inr)}
            </span>
          )}
          {car.is_certified && (
            <span
              style={{
                background: "var(--green-soft)",
                color: "var(--green)",
                fontSize: 11,
                fontWeight: 600,
                padding: "2px 7px",
                borderRadius: 4,
                display: "inline-flex",
                alignItems: "center",
                gap: 3,
              }}
            >
              <CheckCircle2 size={11} />
              Certified
            </span>
          )}
          {isReserved && (
            <span
              style={{
                background: "var(--amber-soft)",
                color: "var(--amber)",
                fontSize: 11,
                fontWeight: 600,
                padding: "2px 7px",
                borderRadius: 4,
              }}
            >
              {car.status}
            </span>
          )}
        </div>
      </div>

      {/* Body */}
      <div style={{ padding: "14px 15px", display: "flex", flexDirection: "column", gap: 11, flex: 1 }}>
        <div>
          <h3
            style={{
              margin: 0,
              fontSize: 16.5,
              fontWeight: 700,
              lineHeight: 1.35,
              color: "var(--ink)",
              display: "-webkit-box",
              WebkitLineClamp: 2,
              WebkitBoxOrient: "vertical",
              overflow: "hidden",
            }}
          >
            <button
              type="button"
              onClick={() => onInspect(car)}
              style={{
                all: "unset",
                cursor: "pointer",
                display: "inline",
              }}
            >
              {car.title}
            </button>
          </h3>
          <div
            style={{
              marginTop: 7,
              display: "flex",
              alignItems: "baseline",
              justifyContent: "space-between",
              gap: 8,
            }}
          >
            <span className="mono" style={{ fontSize: 19.5, fontWeight: 700, color: "var(--ink)" }}>
              {formatInrShort(car.price_inr)}
            </span>
            {car.emi_est_inr ? (
              <span className="mono" style={{ fontSize: 13, color: "var(--ink-secondary)" }}>
                ~{formatEmi(car.emi_est_inr)}
              </span>
            ) : null}
          </div>
          {car.deal_badge && (
            <div style={{ marginTop: 6, display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <DealValuationPill car={car} />
              {car.cohort_median_inr ? (
                <span className="mono" style={{ fontSize: 11, color: "var(--ink-secondary)" }}>
                  Mkt {formatInrShort(car.cohort_median_inr)}
                </span>
              ) : null}
            </div>
          )}
        </div>

        {/* 4-cell automotive spec strip */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "1fr 1fr",
            gap: "7px 12px",
            padding: "9px 11px",
            background: "var(--bg)",
            borderRadius: 8,
            fontSize: 13.5,
            color: "var(--ink)",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Calendar size={13} color="#5c6370" />
            <span className="mono">{car.year ?? "—"}</span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Gauge size={13} color="#5c6370" />
            <span className="mono">{formatKms(car.kms)}</span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Fuel size={13} color="#5c6370" />
            <span>
              {titleCase(car.fuel_type)}
              {formatDualEfficiency(car) ? ` · ${formatDualEfficiency(car)}` : ""}
            </span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Settings2 size={13} color="#5c6370" />
            <span>{titleCase(car.transmission)}</span>
          </div>
        </div>

        {/* Location + ownership */}
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            fontSize: 11.5,
            color: "var(--ink-secondary)",
            gap: 8,
          }}
        >
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 4,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
            title={car.location || ""}
          >
            <MapPin size={12} />
            {car.location || (car.city ? titleCase(car.city) : "India")}
          </span>
          <span className="mono" style={{ flexShrink: 0 }}>
            {ownerLabel(car.owner_number, car.ownership)}
            {car.rto ? ` · ${car.rto}` : ""}
          </span>
        </div>

        {/* Actions */}
        <div
          style={{
            marginTop: "auto",
            paddingTop: 8,
            borderTop: "1px solid var(--border)",
            display: "flex",
            gap: 6,
          }}
        >
          <button
            type="button"
            onClick={() => onToggleCompare(car)}
            style={{
              flex: 1,
              padding: "6px 8px",
              borderRadius: 6,
              fontSize: 12,
              fontWeight: 600,
              cursor: "pointer",
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              gap: 5,
              background: isCompared ? "var(--accent-soft)" : "var(--surface)",
              color: isCompared ? "var(--accent)" : "var(--ink)",
              border: isCompared ? "1px solid var(--accent)" : "1px solid var(--border-strong)",
            }}
          >
            <GitCompareArrows size={13} />
            {isCompared ? "Pinned" : "Compare"}
          </button>
          <button
            type="button"
            onClick={() => onInspect(car)}
            style={{
              flex: 1,
              padding: "6px 8px",
              borderRadius: 6,
              fontSize: 12,
              fontWeight: 600,
              cursor: "pointer",
              background: "var(--ink)",
              color: "#fff",
              border: "1px solid var(--ink)",
            }}
          >
            Inspect
          </button>
        </div>
      </div>
    </article>
  );
}
