"use client";

import React, { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import {
  ArrowLeft,
  ArrowUp,
  Bookmark,
  Calculator,
  Calendar,
  CarFront,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Fuel,
  Gauge,
  GitCompareArrows,
  MapPin,
  MessageCircle,
  MessageSquare,
  Phone,
  Settings2,
  ShieldCheck,
  Sparkles,
  TrendingDown,
  Video,
} from "lucide-react";
import { BrandMark } from "@/components/BrandMark";
import { CarCard as CarCardView } from "@/components/CarCard";
import {
  calculateMonthlyEmi,
  dealerLabel,
  formatEfficiency,
  formatEmi,
  formatInrShort,
  formatKms,
  ownerLabel,
  titleCase,
} from "@/lib/format";
import { CarCard, CarDetails } from "@/types/car";

const COMPARE_STORAGE_KEY = "carvault_compare_refs";
const SHORTLIST_STORAGE_KEY = "carvault_shortlist_refs";
const HISTORY_STORAGE_KEY = "carvault_session_id";
const PENDING_ASK_KEY = "carvault_pending_ask";

export default function ListingDetailPage() {
  const params = useParams<{ source: string; listingId: string }>();
  const router = useRouter();
  const source = decodeURIComponent(params.source || "");
  const listingId = decodeURIComponent(params.listingId || "");

  const [preview, setPreview] = useState<CarCard | null>(null);
  const [details, setDetails] = useState<CarDetails | null>(null);
  const [loading, setLoading] = useState(true);
  const [notFound, setNotFound] = useState(false);
  const [activePhoto, setActivePhoto] = useState(0);
  const [tab, setTab] = useState<"specs" | "features" | "history">("specs");
  const [downPct, setDownPct] = useState(20);
  const [tenureMonths, setTenureMonths] = useState(60);
  const [carQuestion, setCarQuestion] = useState("");
  const [compareRefs, setCompareRefs] = useState<string[]>([]);
  const [savedRefs, setSavedRefs] = useState<string[]>([]);
  const [similarCars, setSimilarCars] = useState<CarCard[]>([]);
  const [loadingSimilar, setLoadingSimilar] = useState(false);
  const [sameCityOnly, setSameCityOnly] = useState(false);
  const [brokenPhotos, setBrokenPhotos] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      const savedCmp = window.sessionStorage.getItem(COMPARE_STORAGE_KEY);
      if (savedCmp) {
        const parsed = JSON.parse(savedCmp);
        if (Array.isArray(parsed)) setCompareRefs(parsed);
      }
      const savedGarage = window.localStorage.getItem(SHORTLIST_STORAGE_KEY);
      if (savedGarage) {
        const parsedG = JSON.parse(savedGarage);
        if (Array.isArray(parsedG)) setSavedRefs(parsedG);
      }
      const savedPreview = window.sessionStorage.getItem(`carvault_inspect_preview_${source}_${listingId}`);
      if (savedPreview) {
        setPreview(JSON.parse(savedPreview));
      }
    } catch {
      // ignore storage errors
    }
  }, [source, listingId]);

  useEffect(() => {
    if (!source || !listingId) return;
    setLoadingSimilar(true);
    fetch(
      `/api/cars/${encodeURIComponent(source)}/${encodeURIComponent(listingId)}/similar?same_city=${sameCityOnly ? "true" : "false"}&limit=6`,
      { cache: "no-store" }
    )
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data && Array.isArray(data.items)) {
          setSimilarCars(data.items);
        } else {
          setSimilarCars([]);
        }
      })
      .catch(() => setSimilarCars([]))
      .finally(() => setLoadingSimilar(false));
  }, [source, listingId, sameCityOnly]);

  useEffect(() => {
    if (!source || !listingId) return;
    setLoading(true);
    setNotFound(false);
    setActivePhoto(0);
    fetch(`/api/cars/${encodeURIComponent(source)}/${encodeURIComponent(listingId)}`, { cache: "no-store" })
      .then((res) => {
        if (res.status === 401) {
          router.replace("/login");
          return null;
        }
        if (res.status === 404) {
          setNotFound(true);
          return null;
        }
        return res.ok ? res.json() : null;
      })
      .then((data) => {
        if (data) setDetails(data);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [source, listingId, router]);

  const car = details || preview;

  const toggleCompareForRef = (targetRef: string) => {
    setCompareRefs((prev) => {
      const next = prev.includes(targetRef)
        ? prev.filter((r) => r !== targetRef)
        : prev.length >= 4
        ? [...prev.slice(1), targetRef]
        : [...prev, targetRef];
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem(COMPARE_STORAGE_KEY, JSON.stringify(next));
      }
      return next;
    });
  };

  const toggleCompare = () => {
    if (car) toggleCompareForRef(car.ref);
  };

  const toggleSaveForRef = async (targetRef: string) => {
    setSavedRefs((prev) => {
      const next = prev.includes(targetRef)
        ? prev.filter((r) => r !== targetRef)
        : [targetRef, ...prev].slice(0, 40);
      if (typeof window !== "undefined") {
        window.localStorage.setItem(SHORTLIST_STORAGE_KEY, JSON.stringify(next));
      }
      return next;
    });
    const sid = typeof window !== "undefined" ? window.localStorage.getItem(HISTORY_STORAGE_KEY) : null;
    if (sid) {
      fetch(`/api/shortlist/${encodeURIComponent(sid)}/toggle`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ref: targetRef }),
      }).catch(() => {});
    }
  };

  const handleAskAdvisor = (question: string) => {
    if (!car || !question.trim()) return;
    const prompt = `Regarding the ${car.title} (${formatInrShort(car.price_inr)}): ${question.trim()}`;
    if (typeof window !== "undefined") {
      window.sessionStorage.setItem(
        PENDING_ASK_KEY,
        JSON.stringify({ prompt, focused_ref: car.ref })
      );
    }
    router.push("/");
  };

  const photos = (
    details?.gallery_images && details.gallery_images.length > 0
      ? details.gallery_images
      : car?.image_url
      ? [car.image_url]
      : []
  ).filter((src) => !brokenPhotos[src]);

  const price = details?.price_inr ?? car?.price_inr ?? null;
  const liveEmi = price && price > 0 ? calculateMonthlyEmi(price, downPct, 9.75, tenureMonths) : 0;
  const isCompared = car ? compareRefs.includes(car.ref) : false;
  const isSaved = car ? savedRefs.includes(car.ref) : false;

  return (
    <div className="detail-shell">
      {/* Dedicated Top Header */}
      <header className="listing-detail-header">
        <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
          <button
            type="button"
            onClick={() => router.push("/")}
            style={{
              padding: "6px 11px",
              borderRadius: 8,
              border: "1px solid var(--border-strong)",
              background: "var(--surface)",
              color: "var(--ink)",
              fontSize: 12.5,
              fontWeight: 600,
              cursor: "pointer",
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              whiteSpace: "nowrap",
            }}
          >
            <ArrowLeft size={14} />
            <span className="label-full">Back to Showroom</span>
            <span className="label-compact">Back</span>
          </button>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <BrandMark size={26} />
            <span className="listing-header-brand-text" style={{ fontWeight: 700, fontSize: 15, letterSpacing: "-0.02em" }}>
              CarVault
            </span>
          </div>
        </div>

        {car && (
          <div className="listing-header-actions">
            <button
              type="button"
              onClick={() => toggleSaveForRef(car.ref)}
              style={{
                padding: "7px 11px",
                borderRadius: 8,
                border: isSaved ? "1px solid var(--accent)" : "1px solid var(--border-strong)",
                background: isSaved ? "var(--accent-soft)" : "var(--surface)",
                color: isSaved ? "var(--accent)" : "var(--ink)",
                fontSize: 12.5,
                fontWeight: 600,
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                whiteSpace: "nowrap",
              }}
            >
              <Bookmark size={14} fill={isSaved ? "currentColor" : "none"} />
              <span className="label-full">{isSaved ? "Saved in Garage" : "Save to Garage"}</span>
              <span className="label-compact">{isSaved ? "Saved" : "Save"}</span>
            </button>
            <button
              type="button"
              onClick={toggleCompare}
              style={{
                padding: "7px 11px",
                borderRadius: 8,
                border: isCompared ? "1px solid var(--accent)" : "1px solid var(--border-strong)",
                background: isCompared ? "var(--accent-soft)" : "var(--surface)",
                color: isCompared ? "var(--accent)" : "var(--ink)",
                fontSize: 12.5,
                fontWeight: 600,
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                whiteSpace: "nowrap",
              }}
            >
              <GitCompareArrows size={14} />
              <span className="label-full">{isCompared ? "Pinned to Compare" : "Pin to Compare"}</span>
              <span className="label-compact">{isCompared ? "Pinned" : "Compare"}</span>
            </button>
          </div>
        )}
      </header>

      {/* Center Stage Content */}
      <main className="detail-main">
        {notFound ? (
          <div
            style={{
              maxWidth: 520,
              margin: "60px auto",
              background: "var(--surface)",
              border: "1px solid var(--border)",
              borderRadius: 16,
              padding: 32,
              textAlign: "center",
            }}
          >
            <CarFront size={40} color="var(--ink-secondary)" style={{ margin: "0 auto 12px" }} />
            <h1 style={{ margin: "0 0 8px", fontSize: 20, fontWeight: 700 }}>Listing unavailable</h1>
            <p style={{ margin: "0 0 20px", fontSize: 14, color: "var(--ink-secondary)" }}>
              This vehicle may have been sold or removed from verified inventory.
            </p>
            <button
              type="button"
              onClick={() => router.push("/")}
              style={{
                padding: "10px 20px",
                borderRadius: 9,
                border: "none",
                background: "var(--ink)",
                color: "#fff",
                fontSize: 13.5,
                fontWeight: 600,
                cursor: "pointer",
              }}
            >
              Return to Showroom
            </button>
          </div>
        ) : !car ? (
          <div style={{ maxWidth: 720, margin: "40px auto", color: "var(--ink-secondary)", fontSize: 14 }}>
            Loading vehicle inspection dossier...
          </div>
        ) : (
          <div className="listing-detail-grid">
            {/* Left Showcase Column */}
            <div style={{ display: "flex", flexDirection: "column", gap: 18, minWidth: 0 }}>
              {/* Gallery Stage */}
              <div
                style={{
                  background: "var(--surface)",
                  border: "1px solid var(--border)",
                  borderRadius: 16,
                  overflow: "hidden",
                  padding: 12,
                }}
              >
                <div
                  style={{
                    position: "relative",
                    aspectRatio: "16 / 10",
                    background: "#ebe8e0",
                    borderRadius: 11,
                    overflow: "hidden",
                  }}
                >
                  {photos.length > 0 ? (
                    <img
                      src={photos[activePhoto] || photos[0]}
                      alt={car.title}
                      onError={() => {
                        const failed = photos[activePhoto] || photos[0];
                        if (failed) {
                          setBrokenPhotos((prev) => ({ ...prev, [failed]: true }));
                          setActivePhoto(0);
                        }
                      }}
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
                        gap: 8,
                      }}
                    >
                      <CarFront size={44} strokeWidth={1.5} />
                      <span style={{ fontSize: 13 }}>No vehicle photos available</span>
                    </div>
                  )}

                  {photos.length > 1 && (
                    <>
                      <button
                        type="button"
                        className="gallery-nav-btn"
                        aria-label="Previous photo"
                        onClick={() => setActivePhoto((p) => (p - 1 + photos.length) % photos.length)}
                        style={{
                          position: "absolute",
                          left: 12,
                          top: "50%",
                          transform: "translateY(-50%)",
                          width: 36,
                          height: 36,
                          borderRadius: "50%",
                          border: "1px solid rgba(255,255,255,0.4)",
                          background: "rgba(17, 19, 21, 0.72)",
                          color: "#fff",
                          display: "inline-flex",
                          alignItems: "center",
                          justifyContent: "center",
                          cursor: "pointer",
                        }}
                      >
                        <ChevronLeft size={18} />
                      </button>
                      <button
                        type="button"
                        className="gallery-nav-btn"
                        aria-label="Next photo"
                        onClick={() => setActivePhoto((p) => (p + 1) % photos.length)}
                        style={{
                          position: "absolute",
                          right: 12,
                          top: "50%",
                          transform: "translateY(-50%)",
                          width: 36,
                          height: 36,
                          borderRadius: "50%",
                          border: "1px solid rgba(255,255,255,0.4)",
                          background: "rgba(17, 19, 21, 0.72)",
                          color: "#fff",
                          display: "inline-flex",
                          alignItems: "center",
                          justifyContent: "center",
                          cursor: "pointer",
                        }}
                      >
                        <ChevronRight size={18} />
                      </button>
                      <span
                        className="mono"
                        style={{
                          position: "absolute",
                          right: 12,
                          bottom: 12,
                          background: "rgba(17, 19, 21, 0.78)",
                          color: "#fff",
                          fontSize: 11.5,
                          fontWeight: 600,
                          padding: "3px 9px",
                          borderRadius: 999,
                        }}
                      >
                        {activePhoto + 1} / {photos.length}
                      </span>
                    </>
                  )}
                </div>

                {photos.length > 1 && (
                  <div className="listing-thumbs-strip">
                    {photos.slice(0, 16).map((src, i) => (
                      <img
                        key={src + i}
                        src={src}
                        alt=""
                        onClick={() => setActivePhoto(i)}
                        onError={() => setBrokenPhotos((prev) => ({ ...prev, [src]: true }))}
                        style={{
                          width: 78,
                          height: 54,
                          objectFit: "cover",
                          borderRadius: 7,
                          cursor: "pointer",
                          border: i === activePhoto ? "2px solid var(--accent)" : "1px solid var(--border)",
                          flexShrink: 0,
                          opacity: i === activePhoto ? 1 : 0.8,
                        }}
                      />
                    ))}
                  </div>
                )}
              </div>

              {/* Core Spec Matrix */}
              <div
                style={{
                  background: "var(--surface)",
                  border: "1px solid var(--border)",
                  borderRadius: 16,
                  padding: 20,
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(min(145px, 100%), 1fr))",
                  gap: 16,
                }}
              >
                <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                  <span style={{ fontSize: 11.5, color: "var(--ink-secondary)", display: "inline-flex", alignItems: "center", gap: 5 }}>
                    <Calendar size={12} /> Year
                  </span>
                  <span className="mono" style={{ fontSize: 15, fontWeight: 700 }}>
                    {details?.make_month_year || car.year || "—"}
                  </span>
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                  <span style={{ fontSize: 11.5, color: "var(--ink-secondary)", display: "inline-flex", alignItems: "center", gap: 5 }}>
                    <Gauge size={12} /> Odometer
                  </span>
                  <span className="mono" style={{ fontSize: 15, fontWeight: 700 }}>{formatKms(car.kms)}</span>
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                  <span style={{ fontSize: 11.5, color: "var(--ink-secondary)", display: "inline-flex", alignItems: "center", gap: 5 }}>
                    <Fuel size={12} /> Fuel & Mileage
                  </span>
                  <span style={{ fontSize: 14.5, fontWeight: 700 }}>
                    {titleCase(car.fuel_type)}
                    {(car.arai_efficiency_value ?? car.efficiency_value)
                      ? ` · ARAI ${formatEfficiency(car.arai_efficiency_value ?? car.efficiency_value, car.arai_efficiency_unit ?? car.efficiency_unit)}`
                      : ""}
                  </span>
                  {car.user_efficiency_value ? (
                    <span style={{ fontSize: 12, color: "var(--ink-secondary)", fontWeight: 600 }}>
                      User-Reported: {formatEfficiency(car.user_efficiency_value, car.user_efficiency_unit)}
                    </span>
                  ) : null}
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                  <span style={{ fontSize: 11.5, color: "var(--ink-secondary)", display: "inline-flex", alignItems: "center", gap: 5 }}>
                    <Settings2 size={12} /> Transmission
                  </span>
                  <span style={{ fontSize: 14.5, fontWeight: 700 }}>{car.gearbox_detail || titleCase(car.transmission)}</span>
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                  <span style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>Ownership</span>
                  <span className="mono" style={{ fontSize: 14.5, fontWeight: 700 }}>{ownerLabel(car.owner_number, car.ownership)}</span>
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                  <span style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>RTO / Color</span>
                  <span className="mono" style={{ fontSize: 14.5, fontWeight: 700 }}>
                    {[car.rto, car.color].filter(Boolean).join(" · ") || "—"}
                  </span>
                </div>
              </div>

              {/* Detailed Inspection Tabs */}
              <div
                style={{
                  background: "var(--surface)",
                  border: "1px solid var(--border)",
                  borderRadius: 16,
                  padding: 20,
                }}
              >
                <div style={{ display: "flex", gap: 8, borderBottom: "1px solid var(--border)", paddingBottom: 12, flexWrap: "wrap" }}>
                  {(
                    [
                      ["specs", "Specs & Insurance"],
                      ["features", "Features & Benefits"],
                      ["history", "Price History"],
                    ] as const
                  ).map(([k, label]) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => setTab(k)}
                      style={{
                        padding: "7px 14px",
                        borderRadius: 8,
                        border: "none",
                        fontSize: 13,
                        fontWeight: 600,
                        cursor: "pointer",
                        background: tab === k ? "var(--ink)" : "var(--bg)",
                        color: tab === k ? "#fff" : "var(--ink-secondary)",
                      }}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                {loading && !details ? (
                  <div style={{ padding: "20px 0", fontSize: 13, color: "var(--ink-secondary)" }}>
                    Loading complete inspection record…
                  </div>
                ) : (
                  <div style={{ paddingTop: 16, fontSize: 13 }}>
                    {tab === "specs" && (
                      <div className="listing-spec-grid">
                        {details?.registration_type && (
                          <div style={{ display: "flex", justifyContent: "space-between", padding: "7px 0", borderBottom: "1px solid var(--border)" }}>
                            <span style={{ color: "var(--ink-secondary)" }}>Registration Type</span>
                            <span style={{ fontWeight: 600 }}>{details.registration_type}</span>
                          </div>
                        )}
                        {details?.registration_number && (
                          <div style={{ display: "flex", justifyContent: "space-between", padding: "7px 0", borderBottom: "1px solid var(--border)" }}>
                            <span style={{ color: "var(--ink-secondary)" }}>Registration No.</span>
                            <span className="mono" style={{ fontWeight: 600 }}>{details.registration_number}</span>
                          </div>
                        )}
                        {details?.modifications && (
                          <div style={{ display: "flex", justifyContent: "space-between", padding: "7px 0", borderBottom: "1px solid var(--border)" }}>
                            <span style={{ color: "var(--ink-secondary)" }}>Modifications</span>
                            <span style={{ fontWeight: 600 }}>{details.modifications}</span>
                          </div>
                        )}
                        {details?.insurance_type && (
                          <div style={{ display: "flex", justifyContent: "space-between", padding: "7px 0", borderBottom: "1px solid var(--border)" }}>
                            <span style={{ color: "var(--ink-secondary)" }}>Insurance</span>
                            <span style={{ fontWeight: 600 }}>
                              {details.insurance_type} {details.insurance_validity ? `(${details.insurance_validity})` : ""}
                            </span>
                          </div>
                        )}
                        {details?.warranty && (
                          <div style={{ display: "flex", justifyContent: "space-between", padding: "7px 0", borderBottom: "1px solid var(--border)" }}>
                            <span style={{ color: "var(--ink-secondary)" }}>Warranty</span>
                            <span style={{ fontWeight: 600 }}>{details.warranty}</span>
                          </div>
                        )}
                        {details?.specs && Object.entries(details.specs).length > 0 ? (
                          Object.entries(details.specs).map(([k, v]) => (
                            <div key={k} style={{ display: "flex", justifyContent: "space-between", gap: 12, padding: "7px 0", borderBottom: "1px solid var(--border)", minWidth: 0 }}>
                              <span style={{ color: "var(--ink-secondary)", flexShrink: 0 }}>{k}</span>
                              <span className="mono" style={{ fontWeight: 600, textAlign: "right", minWidth: 0, overflowWrap: "anywhere" }}>
                                {typeof v === "object" ? JSON.stringify(v) : String(v)}
                              </span>
                            </div>
                          ))
                        ) : (
                          <div style={{ color: "var(--ink-secondary)", gridColumn: "1 / -1" }}>
                            {details?.description || "No additional spec entries recorded for this vehicle."}
                          </div>
                        )}
                      </div>
                    )}

                    {tab === "features" && (
                      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                        {details?.benefits && details.benefits.length > 0 && (
                          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                            {details.benefits.map((b) => (
                              <span key={b} style={{ background: "var(--green-soft)", color: "var(--green)", padding: "5px 10px", borderRadius: 6, fontSize: 12, fontWeight: 600 }}>
                                {b}
                              </span>
                            ))}
                          </div>
                        )}
                        {details?.features && Object.entries(details.features).length > 0 ? (
                          <div className="listing-spec-grid">
                            {Object.entries(details.features).map(([cat, val]) => (
                              <div key={cat} style={{ background: "var(--bg)", borderRadius: 10, padding: 12 }}>
                                <div style={{ fontWeight: 700, marginBottom: 4 }}>{cat}</div>
                                <div style={{ color: "var(--ink-secondary)", lineHeight: 1.55, fontSize: 12.5 }}>
                                  {Array.isArray(val) ? val.join(" · ") : String(val)}
                                </div>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <div style={{ color: "var(--ink-secondary)" }}>No structured feature list provided.</div>
                        )}
                      </div>
                    )}

                    {tab === "history" && (
                      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                        {details?.price_history && details.price_history.length > 0 ? (
                          details.price_history.map((h, i) => (
                            <div key={i} style={{ display: "flex", justifyContent: "space-between", padding: "9px 12px", background: "var(--bg)", borderRadius: 8 }}>
                              <span className="mono" style={{ fontWeight: 700 }}>{formatInrShort(h.price_inr)}</span>
                              <span className="mono" style={{ color: "var(--ink-secondary)", fontSize: 12 }}>
                                {new Date(h.recorded_at).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" })}
                              </span>
                            </div>
                          ))
                        ) : (
                          <div style={{ color: "var(--ink-secondary)" }}>Single price snapshot recorded so far.</div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>

            {/* Right Decision & Advisor Column */}
            <div className="listing-sticky-col">
              <div
                style={{
                  background: "var(--surface)",
                  border: "1px solid var(--border)",
                  borderRadius: 16,
                  padding: 20,
                  display: "flex",
                  flexDirection: "column",
                  gap: 12,
                }}
              >
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
                  <span
                    style={{
                      background: car.dealer_type === "local" ? "#141619" : "var(--bg)",
                      color: car.dealer_type === "local" ? "#fff" : "var(--ink)",
                      border: car.dealer_type === "local" ? "none" : "1px solid var(--border)",
                      fontSize: 11.5,
                      fontWeight: 600,
                      padding: "3px 9px",
                      borderRadius: 6,
                    }}
                  >
                    {dealerLabel(car.source, car.dealer_type)}
                  </span>
                  {car.url && (
                    <a
                      href={car.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      style={{
                        background: "var(--surface)",
                        color: "var(--ink)",
                        border: "1px solid var(--border-strong)",
                        fontSize: 11.5,
                        fontWeight: 600,
                        padding: "3px 9px",
                        borderRadius: 6,
                        textDecoration: "none",
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 4,
                      }}
                    >
                      Visit Listing
                      <ExternalLink size={11} />
                    </a>
                  )}
                  {car.is_certified && (
                    <span
                      style={{
                        background: "var(--green-soft)",
                        color: "var(--green)",
                        fontSize: 11.5,
                        fontWeight: 600,
                        padding: "3px 9px",
                        borderRadius: 6,
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 4,
                      }}
                    >
                      <CheckCircle2 size={12} />
                      Certified
                    </span>
                  )}
                  {car.savings_inr ? (
                    <span
                      style={{
                        background: "var(--green-soft)",
                        color: "var(--green)",
                        fontSize: 11.5,
                        fontWeight: 700,
                        padding: "3px 9px",
                        borderRadius: 6,
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 4,
                      }}
                    >
                      <TrendingDown size={12} />
                      Save {formatInrShort(car.savings_inr)}
                    </span>
                  ) : null}
                </div>
                {car.also_listed_on && car.also_listed_on.length > 0 && (
                  <div
                    style={{
                      background: "var(--bg)",
                      border: "1px solid var(--border)",
                      borderRadius: 10,
                      padding: "8px 10px",
                      fontSize: 12,
                      color: "var(--ink-secondary)",
                      display: "flex",
                      flexDirection: "column",
                      gap: 4,
                    }}
                  >
                    <span style={{ fontWeight: 600, color: "var(--ink)" }}>
                      Also listed on {car.also_listed_on.length} other platform{car.also_listed_on.length > 1 ? "s" : ""} (same reg.):
                    </span>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                      {car.also_listed_on.map((alt) => (
                        <a
                          key={alt.ref}
                          href={alt.url || `/cars/${encodeURIComponent(alt.source)}/${encodeURIComponent(alt.listing_id)}`}
                          target={alt.url ? "_blank" : undefined}
                          rel={alt.url ? "noopener noreferrer" : undefined}
                          style={{
                            fontSize: 11.5,
                            fontWeight: 600,
                            color: "var(--accent)",
                            textDecoration: "none",
                          }}
                        >
                          {dealerLabel(alt.source)} {alt.price_inr ? `(${formatInrShort(alt.price_inr)})` : ""}
                        </a>
                      ))}
                    </div>
                  </div>
                )}

                <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700, lineHeight: 1.28, letterSpacing: "-0.02em" }}>
                  {car.title}
                </h1>

                <div style={{ fontSize: 13, color: "var(--ink-secondary)", display: "flex", alignItems: "center", gap: 6 }}>
                  <MapPin size={14} />
                  {car.city ? titleCase(car.city) : car.location || "Verified Hub across India"}
                </div>

                <div
                  style={{
                    marginTop: 4,
                    paddingTop: 14,
                    borderTop: "1px solid var(--border)",
                    display: "flex",
                    alignItems: "baseline",
                    justifyContent: "space-between",
                    gap: 10,
                  }}
                >
                  <span className="mono" style={{ fontSize: 28, fontWeight: 700, color: "var(--ink)" }}>
                    {formatInrShort(price)}
                  </span>
                  {liveEmi > 0 && (
                    <span className="mono" style={{ fontSize: 13.5, fontWeight: 600, color: "var(--accent)" }}>
                      ~{formatEmi(liveEmi)}
                    </span>
                  )}
                </div>

                {car.deal_badge && (
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 8,
                      padding: "8px 10px",
                      borderRadius: 9,
                      background:
                        car.deal_badge === "Great Deal"
                          ? "var(--green-soft)"
                          : car.deal_badge === "Fair Price"
                            ? "#e9f1fc"
                            : "var(--amber-soft)",
                      color:
                        car.deal_badge === "Great Deal"
                          ? "var(--green)"
                          : car.deal_badge === "Fair Price"
                            ? "#1f4d8c"
                            : "var(--amber)",
                      fontSize: 12.5,
                      fontWeight: 700,
                    }}
                  >
                    <span>
                      {car.deal_badge}
                      {car.price_vs_market_pct != null
                        ? ` (${car.price_vs_market_pct > 0 ? "+" : ""}${car.price_vs_market_pct}% vs cohort)`
                        : ""}
                    </span>
                    {car.cohort_median_inr ? (
                      <span className="mono" style={{ fontSize: 11.5 }}>
                        Median {formatInrShort(car.cohort_median_inr)}
                        {car.cohort_size ? ` (${car.cohort_size})` : ""}
                      </span>
                    ) : null}
                  </div>
                )}

                <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--ink-secondary)" }}>
                  <ShieldCheck size={14} color="var(--green)" />
                  Verified dealer inventory · Live pricing & inspection dossier
                </div>

                {(details?.contact_phone || details?.whatsapp_url || details?.video_url) && (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8, paddingTop: 4 }}>
                    {details?.contact_phone && (
                      <a
                        href={`tel:${details.contact_phone}`}
                        style={{
                          padding: "7px 12px",
                          borderRadius: 8,
                          border: "1px solid var(--border-strong)",
                          background: "var(--bg)",
                          color: "var(--ink)",
                          fontSize: 12.5,
                          fontWeight: 600,
                          textDecoration: "none",
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 6,
                        }}
                      >
                        <Phone size={13} />
                        {details.contact_phone}
                      </a>
                    )}
                    {details?.whatsapp_url && (
                      <a
                        href={details.whatsapp_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        style={{
                          padding: "7px 12px",
                          borderRadius: 8,
                          border: "1px solid var(--green)",
                          background: "var(--green-soft)",
                          color: "var(--green)",
                          fontSize: 12.5,
                          fontWeight: 600,
                          textDecoration: "none",
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 6,
                        }}
                      >
                        <MessageCircle size={13} />
                        WhatsApp Dealer
                      </a>
                    )}
                    {details?.video_url && (
                      <a
                        href={details.video_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        style={{
                          padding: "7px 12px",
                          borderRadius: 8,
                          border: "1px solid var(--border-strong)",
                          background: "var(--surface)",
                          color: "var(--ink)",
                          fontSize: 12.5,
                          fontWeight: 600,
                          textDecoration: "none",
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 6,
                        }}
                      >
                        <Video size={13} />
                        Walkaround Video
                      </a>
                    )}
                  </div>
                )}
              </div>

              {/* Interactive EMI Calculator */}
              {price && price > 0 ? (
                <div
                  style={{
                    background: "var(--surface)",
                    border: "1px solid var(--border)",
                    borderRadius: 16,
                    padding: 18,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
                    <span style={{ fontSize: 14, fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 7 }}>
                      <Calculator size={15} color="var(--accent)" />
                      EMI Estimator (9.75% p.a.)
                    </span>
                    <span className="mono" style={{ fontSize: 17, fontWeight: 700, color: "var(--accent)" }}>
                      {formatEmi(liveEmi)}
                    </span>
                  </div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 11, fontSize: 12.5 }}>
                    <label className="listing-emi-down-row">
                      <span>Down payment ({downPct}% · {formatInrShort(Math.round((price * downPct) / 100))})</span>
                      <input
                        type="range"
                        className="listing-emi-slider"
                        min={10}
                        max={60}
                        step={5}
                        value={downPct}
                        onChange={(e) => setDownPct(Number(e.target.value))}
                      />
                    </label>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <span>Loan tenure</span>
                      <div style={{ display: "flex", gap: 6 }}>
                        {[36, 48, 60, 72].map((m) => (
                          <button
                            key={m}
                            type="button"
                            onClick={() => setTenureMonths(m)}
                            className="mono"
                            style={{
                              padding: "4px 9px",
                              borderRadius: 6,
                              fontSize: 12,
                              fontWeight: 600,
                              cursor: "pointer",
                              border: tenureMonths === m ? "1px solid var(--ink)" : "1px solid var(--border-strong)",
                              background: tenureMonths === m ? "var(--ink)" : "var(--surface)",
                              color: tenureMonths === m ? "#fff" : "var(--ink)",
                            }}
                          >
                            {m / 12}Y
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                </div>
              ) : null}

              {/* Ask Advisor about this car */}
              <div
                style={{
                  background: "var(--accent-soft)",
                  border: "1px solid #f0cabd",
                  borderRadius: 16,
                  padding: 18,
                  display: "flex",
                  flexDirection: "column",
                  gap: 11,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 14, fontWeight: 700, color: "var(--ink)" }}>
                  <Sparkles size={15} color="var(--accent)" />
                  Ask Advisor about this car
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {[
                    "Is this price fair & what is the total cost?",
                    "Find similar alternatives",
                    "Summarize key specs & ownership highlights",
                  ].map((q) => (
                    <button
                      key={q}
                      type="button"
                      onClick={() => handleAskAdvisor(q)}
                      style={{
                        textAlign: "left",
                        padding: "8px 12px",
                        borderRadius: 9,
                        border: "1px solid #e6b8a8",
                        background: "var(--surface)",
                        color: "var(--ink)",
                        fontSize: 12.5,
                        fontWeight: 600,
                        cursor: "pointer",
                      }}
                    >
                      {q}
                    </button>
                  ))}
                </div>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!carQuestion.trim()) return;
                    handleAskAdvisor(carQuestion);
                  }}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    background: "var(--surface)",
                    border: "1px solid var(--border-strong)",
                    borderRadius: 10,
                    padding: "5px 6px 5px 11px",
                  }}
                >
                  <MessageSquare size={14} color="var(--ink-secondary)" />
                  <input
                    type="text"
                    value={carQuestion}
                    onChange={(e) => setCarQuestion(e.target.value)}
                    placeholder="Ask about mileage, insurance, EMI..."
                    style={{
                      flex: 1,
                      minWidth: 0,
                      border: "none",
                      outline: "none",
                      background: "transparent",
                      fontSize: 13,
                      color: "var(--ink)",
                      padding: "5px 0",
                    }}
                  />
                  <button
                    type="submit"
                    disabled={!carQuestion.trim()}
                    aria-label="Ask Advisor"
                    style={{
                      width: 30,
                      height: 30,
                      borderRadius: 8,
                      border: "none",
                      background: carQuestion.trim() ? "var(--accent)" : "#d5d1c6",
                      color: "#fff",
                      display: "inline-flex",
                      alignItems: "center",
                      justifyContent: "center",
                      cursor: carQuestion.trim() ? "pointer" : "not-allowed",
                    }}
                  >
                    <ArrowUp size={15} />
                  </button>
                </form>
              </div>
            </div>
          </div>
        )}

        {/* Similar Alternatives Section */}
        {!notFound && car && (
          <section style={{ marginTop: 32 }}>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 12,
                flexWrap: "wrap",
                marginBottom: 14,
              }}
            >
              <div>
                <h2 style={{ margin: 0, fontSize: 18, fontWeight: 700, letterSpacing: "-0.015em" }}>
                  Similar Alternatives
                </h2>
                <div style={{ fontSize: 12.5, color: "var(--ink-secondary)", marginTop: 2 }}>
                  Comparable body type, year window, and budget across verified dealers
                </div>
              </div>
              {car.city && (
                <button
                  type="button"
                  onClick={() => setSameCityOnly((v) => !v)}
                  style={{
                    padding: "6px 12px",
                    borderRadius: 999,
                    border: sameCityOnly ? "1px solid var(--accent)" : "1px solid var(--border-strong)",
                    background: sameCityOnly ? "var(--accent-soft)" : "var(--surface)",
                    color: sameCityOnly ? "var(--accent)" : "var(--ink)",
                    fontSize: 12.5,
                    fontWeight: 600,
                    cursor: "pointer",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 5,
                  }}
                >
                  <MapPin size={13} />
                  Same City Only ({titleCase(car.city)})
                </button>
              )}
            </div>

            {loadingSimilar ? (
              <div style={{ padding: 20, fontSize: 13, color: "var(--ink-secondary)" }}>
                Finding similar vehicles…
              </div>
            ) : similarCars.length === 0 ? (
              <div
                style={{
                  background: "var(--surface)",
                  border: "1px solid var(--border)",
                  borderRadius: 12,
                  padding: 18,
                  fontSize: 13,
                  color: "var(--ink-secondary)",
                }}
              >
                No comparable active alternatives matched{sameCityOnly ? ` in ${titleCase(car.city)}` : ""}.
              </div>
            ) : (
              <div className="similar-grid">
                {similarCars.map((alt) => (
                  <CarCardView
                    key={alt.ref}
                    car={alt}
                    isCompared={compareRefs.includes(alt.ref)}
                    isSaved={savedRefs.includes(alt.ref)}
                    onToggleCompare={(c) => toggleCompareForRef(c.ref)}
                    onToggleSave={(c) => toggleSaveForRef(c.ref)}
                    onInspect={(c) => {
                      if (typeof window !== "undefined") {
                        window.sessionStorage.setItem(
                          `carvault_inspect_preview_${c.source}_${c.listing_id}`,
                          JSON.stringify(c)
                        );
                      }
                      router.push(`/cars/${encodeURIComponent(c.source)}/${encodeURIComponent(c.listing_id)}`);
                    }}
                  />
                ))}
              </div>
            )}
          </section>
        )}
      </main>
    </div>
  );
}
