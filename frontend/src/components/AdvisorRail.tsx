"use client";

import React, { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { AutoMorphOrb, AUTO_ORB_SHAPES, type AutoOrbShape } from "@/components/AutoMorphOrb";
import { CarCard as CarCardView } from "@/components/CarCard";
import { QuestionDock } from "@/components/QuestionDock";
import {
  ArrowRight,
  ArrowUp,
  ChevronDown,
  ChevronUp,
  LayoutGrid,
  SlidersHorizontal,
  Square,
} from "lucide-react";
import { AmbiguityFlag, CarCard, ChatTurn, SearchFilters } from "@/types/car";
import { formatInrShort } from "@/lib/format";

interface Props {
  turns: ChatTurn[];
  isStreaming: boolean;
  statusText: string | null;
  compareRefs: string[];
  savedRefs?: string[];
  activeFilterCount: number;
  totalCatalogMatches: number;
  onSend: (msg: string) => void;
  onStop?: () => void;
  onResolveAmbiguity: (flag: AmbiguityFlag, choice: "emi" | "lakh") => void;
  onInspectCar: (car: CarCard) => void;
  onToggleCompare: (car: CarCard) => void;
  onToggleSave?: (car: CarCard) => void;
  onOpenCatalog: (turnFilters?: Partial<SearchFilters>) => void;
}

const STARTER_PROMPTS: Array<{ tag: string; prompt: string; orb: AutoOrbShape }> = [
  { tag: "Guided search", prompt: "Help me find the right family SUV", orb: "car" },
  { tag: "Specific model", prompt: "Show me Hyundai i20 N Line options", orb: "wheel" },
  { tag: "High mileage", prompt: "Diesel hatchback under ₹10L", orb: "gauge" },
  { tag: "City & gearbox", prompt: "Automatic SUV in Delhi NCR under ₹15L", orb: "gearbox" },
];

function cleanReplyText(raw: string): string {
  let trimmed = raw.trim();
  if (trimmed.startsWith("```")) {
    trimmed = trimmed.replace(/^```(?:json)?\s*|\s*```$/gi, "").trim();
  }
  if (trimmed.startsWith("{") && trimmed.includes('"reply"')) {
    try {
      const parsed = JSON.parse(trimmed);
      if (typeof parsed.reply === "string") return parsed.reply;
    } catch {
      // Partial streamed JSON or plain text; return as-is
    }
  }
  return raw;
}

export function statusToOrbState(status: string | null): AutoOrbShape {
  const s = (status || "").toLowerCase();
  if (s.includes("search")) return "road";
  if (s.includes("spec") || s.includes("compar") || s.includes("emi")) return "gauge";
  if (s.includes("similar")) return "wheel";
  if (s.includes("question") || s.includes("option")) return "gearbox";
  if (s.includes("compos")) return "steering";
  if (s.includes("detail") || s.includes("inspect")) return "car";
  if (
    s.includes("mull") ||
    s.includes("think") ||
    s.includes("brainstorm") ||
    s.includes("understand") ||
    s.includes("connect")
  ) {
    return "piston";
  }
  return "piston";
}

const THINKING_PHRASES: Record<AutoOrbShape, string[]> = {
  piston: [
    "Firing up the engine…",
    "Checking under the hood…",
    "Warming up the cylinders…",
    "Revving through your brief…",
    "Popping the bonnet on your shortlist…",
    "Tuning into your drive style…",
    "Ignition on — sizing up the garage…",
    "Reading the road ahead…",
  ],
  road: [
    "Cruising the showroom floor…",
    "Scouring verified bays across India…",
    "Scanning the inventory lot…",
    "Test-driving matches for your budget…",
    "Checking every yard & hub…",
    "Filtering out showroom fluff…",
    "Hunting down clean-title rides…",
    "Sweeping city listings for hidden gems…",
  ],
  car: [
    "Pulling cars into the inspection bay…",
    "Inspecting body, trim & paint…",
    "Checking service & ownership history…",
    "Walking around the vehicle…",
    "Verifying odometer & condition notes…",
    "Checking boot space & cabin specs…",
  ],
  gauge: [
    "Redlining the numbers…",
    "Crunching EMI, down payment & mileage…",
    "Calibrating spec sheets…",
    "Checking the odometer & fuel economy…",
    "Running cost-per-km math…",
    "Benchmarking horsepower, torque & value…",
    "Comparing real-world efficiency…",
  ],
  wheel: [
    "Rotating the lineup…",
    "Lining up sibling trims & rivals…",
    "Comparing contenders wheel-to-wheel…",
    "Scouting smart cross-shop alternatives…",
    "Matching body styles & road manners…",
    "Balancing ride comfort against value…",
  ],
  gearbox: [
    "Shifting gears to narrow it down…",
    "Dialing in your ideal spec…",
    "Finding the right transmission ratio…",
    "Mapping your commute & gearbox needs…",
    "Tuning filters for a cleaner match…",
  ],
  steering: [
    "Steering straight to your top picks…",
    "Parking your best shortlist…",
    "Aligning final recommendations…",
    "Polishing the lineup for you…",
    "Bringing the finalists to the front…",
    "Wrapping up the test-drive notes…",
  ],
  key: [
    "Handing over the keys…",
    "Unlocking showroom details…",
    "Prepping your test-drive shortlist…",
    "Ready on the starting grid…",
  ],
};

const HERO_HEADLINES: Array<[string, string]> = [
  ["Find the right used car,", "without the showroom noise."],
  ["Compare thousands of cars", "in one honest conversation."],
  ["Your next drive, backed by facts", "— never sales pitches."],
  ["Tell us your budget.", "We'll do the legwork."],
  ["Search by EMI, mileage, or city", "— all in plain English."],
  ["Zero dealership guesswork.", "Just cars that fit your drive."],
];

export function AdvisorRail({
  turns,
  isStreaming,
  statusText,
  compareRefs,
  savedRefs = [],
  activeFilterCount,
  totalCatalogMatches,
  onSend,
  onStop,
  onResolveAmbiguity,
  onInspectCar,
  onToggleCompare,
  onToggleSave,
  onOpenCatalog,
}: Props) {
  const [input, setInput] = useState("");
  const [hoveredOrb, setHoveredOrb] = useState<AutoOrbShape | null>(null);
  const [idleIdx, setIdleIdx] = useState(0);
  const [phraseIdx, setPhraseIdx] = useState(0);
  const [headlineIdx, setHeadlineIdx] = useState(0);
  const [expandedTurns, setExpandedTurns] = useState<Record<string, boolean>>({});
  const [dismissedQuestionTurns, setDismissedQuestionTurns] = useState<Record<string, boolean>>({});
  const lastRunSeedRef = useRef(0);
  const endRef = useRef<HTMLDivElement>(null);
  const lastTurnContentLen = turns.length > 0 ? turns[turns.length - 1].content.length : 0;

  useEffect(() => {
    if (turns.length === 0) {
      setHeadlineIdx(Math.floor(Math.random() * HERO_HEADLINES.length));
    }
  }, [turns.length]);

  useEffect(() => {
    if (turns.length > 0 || hoveredOrb !== null) return;
    const id = setInterval(() => {
      setIdleIdx((i) => (i + 1) % AUTO_ORB_SHAPES.length);
    }, 5200);
    return () => clearInterval(id);
  }, [turns.length, hoveredOrb]);

  useEffect(() => {
    if (!isStreaming) return;
    const nextSeed = lastRunSeedRef.current + 1 + Math.floor(Math.random() * 3);
    lastRunSeedRef.current = nextSeed;
    setPhraseIdx(nextSeed);
    const id = setInterval(() => {
      setPhraseIdx((i) => i + 1);
    }, 3800);
    return () => clearInterval(id);
  }, [isStreaming]);

  useEffect(() => {
    if (turns.length > 0) {
      endRef.current?.scrollIntoView({ behavior: isStreaming ? "auto" : "smooth" });
    }
  }, [turns.length, isStreaming, lastTurnContentLen]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || isStreaming) return;
    setInput("");
    onSend(trimmed);
  };

  const orbState = statusToOrbState(statusText);
  const heroOrbShape = hoveredOrb ?? AUTO_ORB_SHAPES[idleIdx % AUTO_ORB_SHAPES.length].id;
  const activeOrbAccent =
    orbState === "road" || orbState === "car" || orbState === "gauge" || orbState === "steering"
      ? "#d94e28"
      : "#111315";
  const phasePhrases = THINKING_PHRASES[orbState] || THINKING_PHRASES.piston;
  const activeThinkingPhrase = phasePhrases[phraseIdx % phasePhrases.length];
  const [headlineTop, headlineBottom] = HERO_HEADLINES[headlineIdx];

  return (
    <section
      style={{
        flex: 1,
        minHeight: 0,
        display: "flex",
        flexDirection: "column",
        background: "var(--bg)",
      }}
    >
      {/* Scrollable Conversation Canvas */}
      <div className={`advisor-scroll ${turns.length === 0 ? "is-empty" : ""}`}>
        <div
          style={{
            width: "100%",
            maxWidth: 920,
            margin: turns.length === 0 ? "auto" : "0 auto",
            display: "flex",
            flexDirection: "column",
            gap: 26,
          }}
        >
          {turns.length === 0 ? (
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                textAlign: "center",
                gap: 22,
                padding: "8px 0",
              }}
            >
              {/* Interactive Automotive Particle Morph Centerpiece */}
              <div
                role="button"
                tabIndex={0}
                title="Click to cycle automotive animations"
                aria-label="Cycle automotive animation"
                className="advisor-hero-orb"
                onClick={() => setIdleIdx((i) => (i + 1) % AUTO_ORB_SHAPES.length)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setIdleIdx((i) => (i + 1) % AUTO_ORB_SHAPES.length);
                  }
                }}
              >
                <AutoMorphOrb
                  shape={heroOrbShape}
                  size={104}
                  color={hoveredOrb ? "#d94e28" : "#111315"}
                  style={{ width: "79%", height: "79%" }}
                />
              </div>

              <div style={{ maxWidth: 580 }}>
                <h1
                  style={{
                    margin: 0,
                    fontSize: "clamp(24px, 3.6vw, 36px)",
                    fontWeight: 700,
                    letterSpacing: "-0.03em",
                    lineHeight: 1.15,
                    color: "var(--ink)",
                  }}
                >
                  {headlineTop}
                  <br />
                  {headlineBottom}
                </h1>
                <p
                  style={{
                    margin: "12px 0 0",
                    fontSize: 15.5,
                    lineHeight: 1.6,
                    color: "var(--ink-secondary)",
                  }}
                >
                  Ask naturally by budget, EMI, fuel efficiency, or city across{" "}
                  <strong style={{ color: "var(--ink)" }}>
                    {totalCatalogMatches.toLocaleString("en-IN")} verified cars
                  </strong>
                  .
                </p>
              </div>

              {/* Starter Prompt Grid */}
              <div className="advisor-starter-grid">
                {STARTER_PROMPTS.map((item) => (
                  <button
                    key={item.prompt}
                    type="button"
                    onMouseEnter={() => setHoveredOrb(item.orb)}
                    onMouseLeave={() => setHoveredOrb(null)}
                    onClick={() => onSend(item.prompt)}
                    className="starter-card"
                    style={{
                      textAlign: "left",
                      padding: "15px 17px",
                      borderRadius: 14,
                      border: "1px solid var(--border)",
                      background: "var(--surface)",
                      boxShadow: "0 1px 3px rgba(17, 19, 21, 0.03)",
                      cursor: "pointer",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 12,
                    }}
                  >
                    <div style={{ display: "flex", flexDirection: "column", gap: 4, minWidth: 0 }}>
                      <span
                        style={{
                          fontSize: 10.5,
                          fontWeight: 700,
                          textTransform: "uppercase",
                          letterSpacing: "0.07em",
                          color: "var(--accent)",
                        }}
                      >
                        {item.tag}
                      </span>
                      <span style={{ fontSize: 14.5, fontWeight: 600, color: "var(--ink)", lineHeight: 1.35 }}>
                        {item.prompt}
                      </span>
                    </div>
                    <ArrowRight size={15} color="var(--ink-secondary)" style={{ flexShrink: 0 }} />
                  </button>
                ))}
              </div>
            </div>
          ) : (
            turns.map((turn, turnIdx) => {
              const isLastTurn = turnIdx === turns.length - 1;
              const isActivelyStreamingTurn = isStreaming && isLastTurn && turn.role === "assistant";
              return (
                <div
                  key={turn.id}
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    alignItems: turn.role === "user" ? "flex-end" : "flex-start",
                    gap: 14,
                  }}
                >
                  {turn.role === "user" ? (
                    <div className="advisor-user-bubble">{turn.content}</div>
                  ) : (
                    <>
                      {/* Live Orb Thinking / Searching Stage */}
                      {isActivelyStreamingTurn && (
                        <div
                          style={{
                            width: "100%",
                            background: "var(--surface)",
                            border: "1px solid var(--border-strong)",
                            borderRadius: 16,
                            padding: "12px 16px",
                            display: "flex",
                            alignItems: "center",
                            gap: 14,
                            boxShadow: "0 4px 18px rgba(17, 19, 21, 0.05)",
                          }}
                        >
                          <div
                            style={{
                              width: 60,
                              height: 60,
                              borderRadius: 14,
                              background: "var(--bg)",
                              border: "1px solid var(--border)",
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "center",
                              flexShrink: 0,
                            }}
                          >
                            <AutoMorphOrb
                              shape={orbState}
                              size={52}
                              theme="light"
                              color={activeOrbAccent}
                              speed={1.1}
                            />
                          </div>
                          <span style={{ fontSize: 15, fontWeight: 600, color: "var(--ink)" }}>
                            {activeThinkingPhrase}
                          </span>
                        </div>
                      )}

                      {/* Editorial Assistant Prose */}
                      {turn.content && (
                        <div
                          style={{
                            width: "100%",
                            padding: "2px 2px",
                            display: "flex",
                            flexDirection: "column",
                            gap: 8,
                            minWidth: 0,
                          }}
                        >
                          {!isActivelyStreamingTurn && (
                            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                              <AutoMorphOrb
                                shape="car"
                                size={22}
                                theme="light"
                                color="#111315"
                                paused
                              />
                              <span
                                style={{
                                  fontSize: 12,
                                  fontWeight: 700,
                                  color: "var(--ink-secondary)",
                                  letterSpacing: "0.02em",
                                }}
                              >
                                CarVault Advisor
                              </span>
                            </div>
                          )}
                          <div className="advisor-md">
                            <ReactMarkdown
                              remarkPlugins={[remarkGfm]}
                              components={{
                                table: ({ children }) => (
                                  <div className="md-table-wrap">
                                    <table>{children}</table>
                                  </div>
                                ),
                              }}
                            >
                              {cleanReplyText(turn.content)}
                            </ReactMarkdown>
                          </div>
                        </div>
                      )}

                      {/* Ambiguity disambiguation */}
                      {turn.ambiguity && turn.ambiguity.length > 0 && (
                        <div style={{ display: "flex", flexDirection: "column", gap: 8, width: "100%" }}>
                          {turn.ambiguity.map((flag, i) => (
                            <div
                              key={i}
                              style={{
                                background: "var(--amber-soft)",
                                border: "1px solid #ebd2a7",
                                borderRadius: 12,
                                padding: "12px 15px",
                                fontSize: 13.5,
                              }}
                            >
                              <div style={{ fontWeight: 700, color: "var(--amber)", marginBottom: 8 }}>
                                Did you mean ₹{flag.raw_amount.toLocaleString("en-IN")}/mo EMI or ₹
                                {(flag.lakh_option.max_price_inr / 100000).toFixed(0)} Lakhs?
                              </div>
                              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                                <button
                                  type="button"
                                  onClick={() => onResolveAmbiguity(flag, "emi")}
                                  style={{
                                    padding: "7px 12px",
                                    borderRadius: 8,
                                    border: "1px solid var(--accent)",
                                    background: "var(--surface)",
                                    color: "var(--accent)",
                                    fontSize: 12.5,
                                    fontWeight: 600,
                                    cursor: "pointer",
                                  }}
                                >
                                  EMI ≤ ₹{flag.emi_option.max_emi_inr.toLocaleString("en-IN")}/mo (
                                  {flag.emi_option.match_count} cars)
                                </button>
                                <button
                                  type="button"
                                  onClick={() => onResolveAmbiguity(flag, "lakh")}
                                  style={{
                                    padding: "7px 12px",
                                    borderRadius: 8,
                                    border: "1px solid var(--ink)",
                                    background: "var(--ink)",
                                    color: "#fff",
                                    fontSize: 12.5,
                                    fontWeight: 600,
                                    cursor: "pointer",
                                  }}
                                >
                                  Price ≤ {formatInrShort(flag.lakh_option.max_price_inr)} (
                                  {flag.lakh_option.match_count} cars)
                                </button>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}

                      {/* Inline Vehicle Cards Shortlist */}
                      {turn.candidates && turn.candidates.length > 0 && (() => {
                        const topFive = turn.candidates.slice(0, 5);
                        const restThree = turn.candidates.slice(5, 24);
                        const isExpanded = Boolean(expandedTurns[turn.id]);
                        const visibleCars = isExpanded ? [...topFive, ...restThree] : topFive;
                        return (
                          <div style={{ width: "100%", display: "flex", flexDirection: "column", gap: 12 }}>
                            <div
                              style={{
                                display: "flex",
                                alignItems: "center",
                                justifyContent: "space-between",
                                flexWrap: "wrap",
                                gap: 8,
                              }}
                            >
                              <span
                                style={{
                                  fontSize: 12.5,
                                  fontWeight: 700,
                                  color: "var(--ink-secondary)",
                                  letterSpacing: "0.02em",
                                  textTransform: "uppercase",
                                }}
                              >
                                Top {topFive.length} Recommended Options
                                {isExpanded && restThree.length > 0 ? ` · Showing ${visibleCars.length}` : ""}
                              </span>
                              {turn.totalMatches ? (
                                <span className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                                  {turn.totalMatches.toLocaleString("en-IN")} total matches
                                </span>
                              ) : null}
                            </div>

                            <div style={{ display: "flex", flexDirection: "column", gap: 12, width: "100%" }}>
                              {visibleCars.map((c, idx) => (
                                <CarCardView
                                  key={c.ref}
                                  car={c}
                                  rankIndex={idx}
                                  variant="horizontal"
                                  isCompared={compareRefs.includes(c.ref)}
                                  isSaved={savedRefs.includes(c.ref)}
                                  onToggleCompare={onToggleCompare}
                                  onToggleSave={onToggleSave}
                                  onInspect={onInspectCar}
                                />
                              ))}
                            </div>

                            {(restThree.length > 0 || Boolean(turn.totalMatches && turn.totalMatches > 5)) && (
                              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", paddingTop: 2 }}>
                                {restThree.length > 0 && (
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setExpandedTurns((prev) => ({ ...prev, [turn.id]: !isExpanded }))
                                    }
                                    style={{
                                      padding: "8px 14px",
                                      borderRadius: 9,
                                      border: "1px solid var(--border-strong)",
                                      background: "var(--surface)",
                                      color: "var(--ink)",
                                      fontSize: 13,
                                      fontWeight: 600,
                                      cursor: "pointer",
                                      display: "inline-flex",
                                      alignItems: "center",
                                      gap: 6,
                                    }}
                                  >
                                    {isExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                                    {isExpanded
                                      ? "Show top 5 only"
                                      : `View ${restThree.length} more shortlist ${restThree.length === 1 ? "option" : "options"}`}
                                  </button>
                                )}

                                {turn.totalMatches && turn.totalMatches > 5 && (
                                  <button
                                    type="button"
                                    className="advisor-catalog-cta"
                                    onClick={() => onOpenCatalog(turn.filters)}
                                  >
                                    <LayoutGrid size={14} style={{ flexShrink: 0 }} />
                                    <span>
                                      Show all {turn.totalMatches.toLocaleString("en-IN")} matches in Catalog
                                    </span>
                                  </button>
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })()}

                      {/* Quick Follow-up Suggestion Chips */}
                      {isLastTurn && !isStreaming && turn.suggestions && turn.suggestions.length > 0 && (
                        <div style={{ display: "flex", gap: 7, flexWrap: "wrap" }}>
                          {turn.suggestions.map((s) => (
                            <button
                              key={s}
                              type="button"
                              onClick={() => onSend(s)}
                              style={{
                                padding: "6px 13px",
                                borderRadius: 999,
                                border: "1px solid var(--border-strong)",
                                background: "var(--surface)",
                                fontSize: 12.5,
                                fontWeight: 500,
                                color: "var(--ink)",
                                cursor: "pointer",
                              }}
                            >
                              {s}
                            </button>
                          ))}
                        </div>
                      )}
                    </>
                  )}
                </div>
              );
            })
          )}
          <div ref={endRef} />
        </div>
      </div>

      {/* Centered Floating Composer Bar */}
      <div className="composer-dock">
        <div style={{ maxWidth: 820, margin: "0 auto", display: "flex", flexDirection: "column", gap: 8 }}>
          {activeFilterCount > 0 && (
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                padding: "0 6px",
                fontSize: 12,
                color: "var(--ink-secondary)",
                gap: 8,
                flexWrap: "wrap",
              }}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <SlidersHorizontal size={12} color="var(--accent)" />
                <span>
                  <strong style={{ color: "var(--ink)" }}>{activeFilterCount}</strong> active filter
                  {activeFilterCount > 1 ? "s" : ""} ·{" "}
                  <strong style={{ color: "var(--ink)" }}>
                    {totalCatalogMatches.toLocaleString("en-IN")}
                  </strong>{" "}
                  matches
                </span>
              </span>
              <button
                type="button"
                onClick={() => onOpenCatalog()}
                style={{
                  background: "transparent",
                  border: "none",
                  color: "var(--accent)",
                  fontSize: 12,
                  fontWeight: 600,
                  cursor: "pointer",
                  padding: 0,
                }}
              >
                Open Catalog Filters →
              </button>
            </div>
          )}

          {(() => {
            const lastTurn = turns.length > 0 ? turns[turns.length - 1] : null;
            const activeQuestionTurn =
              !isStreaming &&
              lastTurn?.role === "assistant" &&
              lastTurn.questions &&
              lastTurn.questions.length > 0 &&
              !dismissedQuestionTurns[lastTurn.id]
                ? lastTurn
                : null;
            if (!activeQuestionTurn || !activeQuestionTurn.questions) return null;
            return (
              <QuestionDock
                key={activeQuestionTurn.id}
                questions={activeQuestionTurn.questions}
                disabled={isStreaming}
                onSubmit={(answerText) => onSend(answerText)}
                onDismiss={() =>
                  setDismissedQuestionTurns((prev) => ({
                    ...prev,
                    [activeQuestionTurn.id]: true,
                  }))
                }
              />
            );
          })()}

          <form
            onSubmit={handleSubmit}
            style={{
              background: "var(--surface)",
              border: "1px solid var(--border-strong)",
              borderRadius: 18,
              padding: "8px 10px 8px 16px",
              display: "flex",
              alignItems: "center",
              gap: 10,
              boxShadow: "0 6px 24px rgba(17, 19, 21, 0.06)",
            }}
          >
            <input
              type="text"
              className="composer-input"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask by budget, car, city, or compare #1 and #2…"
            />
            {isStreaming ? (
              <button
                type="button"
                onClick={() => onStop?.()}
                aria-label="Stop generating"
                title="Stop generating"
                style={{
                  width: 42,
                  height: 42,
                  borderRadius: 12,
                  border: "none",
                  background: "var(--accent)",
                  color: "#fff",
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  cursor: "pointer",
                  flexShrink: 0,
                  transition: "background 0.14s ease",
                }}
              >
                <Square size={15} fill="#fff" />
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim()}
                aria-label="Send message"
                style={{
                  width: 42,
                  height: 42,
                  borderRadius: 12,
                  border: "none",
                  background: !input.trim() ? "#d7d2c6" : "var(--ink)",
                  color: "#fff",
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  cursor: !input.trim() ? "not-allowed" : "pointer",
                  flexShrink: 0,
                  transition: "background 0.14s ease",
                }}
              >
                <ArrowUp size={18} />
              </button>
            )}
          </form>
        </div>
      </div>
    </section>
  );
}
