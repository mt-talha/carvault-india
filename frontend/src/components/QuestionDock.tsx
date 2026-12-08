"use client";

import React, { useState } from "react";
import { ArrowRight, Check, ChevronLeft, ChevronRight, X } from "lucide-react";
import { FollowupQuestion } from "@/types/car";

interface QuestionDockProps {
  questions: FollowupQuestion[];
  disabled: boolean;
  onSubmit: (answerText: string) => void;
  onDismiss: () => void;
}

/**
 * Interactive composer-docked stepper for multi-question advisor clarifications.
 */
export function QuestionDock({ questions, disabled, onSubmit, onDismiss }: QuestionDockProps) {
  const [selections, setSelections] = useState<Record<string, string[]>>({});
  const [activeIdx, setActiveIdx] = useState(0);
  const [submitted, setSubmitted] = useState(false);

  const isLocked = disabled || submitted;
  const safeIdx = Math.min(activeIdx, Math.max(0, questions.length - 1));
  const currentQ = questions[safeIdx];
  const isSingleImmediate = questions.length === 1 && !currentQ.multi_select;
  const picked = selections[currentQ.id] || [];

  const toggleOption = (q: FollowupQuestion, label: string) => {
    if (isLocked) return;
    if (isSingleImmediate) {
      setSelections({ [q.id]: [label] });
      setSubmitted(true);
      onSubmit(label);
      return;
    }
    setSelections((prev) => {
      const curr = prev[q.id] || [];
      if (q.multi_select) {
        const next = curr.includes(label) ? curr.filter((x) => x !== label) : [...curr, label];
        return { ...prev, [q.id]: next };
      }
      return { ...prev, [q.id]: [label] };
    });
    if (!q.multi_select && safeIdx < questions.length - 1) {
      setActiveIdx(safeIdx + 1);
    }
  };

  const answeredCount = questions.filter((q) => (selections[q.id] || []).length > 0).length;
  const hasAnySelection = answeredCount > 0;

  const handleApply = () => {
    if (isLocked || !hasAnySelection) return;
    const parts: string[] = [];
    for (const q of questions) {
      const qPicked = selections[q.id] || [];
      if (qPicked.length > 0) {
        parts.push(questions.length === 1 ? qPicked.join(", ") : `${q.question} ${qPicked.join(", ")}`);
      }
    }
    if (!parts.length) return;
    setSubmitted(true);
    onSubmit(parts.join(" · "));
  };

  return (
    <div
      style={{
        width: "100%",
        background: "var(--surface)",
        border: "1px solid var(--border-strong)",
        borderRadius: 16,
        padding: "16px 18px 14px",
        display: "flex",
        flexDirection: "column",
        gap: 12,
        boxShadow: "0 8px 28px rgba(17, 19, 21, 0.08)",
      }}
    >
      {/* Top Bar: Question Tabs + Stepper + Dismiss */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
          borderBottom: "1px solid var(--border)",
          paddingBottom: 10,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", minWidth: 0 }}>
          {questions.length > 1 ? (
            questions.map((q, qi) => {
              const isCurrent = qi === safeIdx;
              const qPicked = selections[q.id] || [];
              const isAnswered = qPicked.length > 0;
              return (
                <button
                  key={q.id || qi}
                  type="button"
                  disabled={isLocked}
                  onClick={() => setActiveIdx(qi)}
                  style={{
                    padding: "4px 10px",
                    borderRadius: 999,
                    border: isCurrent
                      ? "1px solid var(--accent)"
                      : isAnswered
                        ? "1px solid var(--ink)"
                        : "1px solid var(--border)",
                    background: isCurrent
                      ? "var(--accent-soft)"
                      : isAnswered
                        ? "var(--ink)"
                        : "var(--bg)",
                    color: isCurrent
                      ? "var(--accent)"
                      : isAnswered
                        ? "#fff"
                        : "var(--ink-secondary)",
                    fontSize: 12,
                    fontWeight: 600,
                    cursor: isLocked ? "default" : "pointer",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 5,
                  }}
                >
                  <span>Q{qi + 1}</span>
                  {isAnswered && <Check size={11} strokeWidth={2.75} />}
                </button>
              );
            })
          ) : (
            <span
              style={{
                fontSize: 12,
                fontWeight: 700,
                color: "var(--ink-secondary)",
                letterSpacing: "0.03em",
                textTransform: "uppercase",
              }}
            >
              Clarifying Question
            </span>
          )}
        </div>

        <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
          {questions.length > 1 && (
            <span className="mono" style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-secondary)" }}>
              {safeIdx + 1} of {questions.length}
            </span>
          )}
          <button
            type="button"
            className="icon-btn"
            onClick={onDismiss}
            aria-label="Dismiss questions"
            title="Dismiss"
            style={{
              width: 28,
              height: 28,
              border: "none",
              background: "transparent",
              color: "var(--ink-secondary)",
            }}
          >
            <X size={16} />
          </button>
        </div>
      </div>

      {/* Active Question Title */}
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
        <div style={{ fontSize: 15.5, fontWeight: 700, color: "var(--ink)", lineHeight: 1.4 }}>
          {currentQ.question}
        </div>
        {currentQ.multi_select && (
          <span style={{ fontSize: 12, fontWeight: 500, color: "var(--ink-secondary)", flexShrink: 0 }}>
            Select one or more
          </span>
        )}
      </div>

      {/* Vertical Stacked Option List */}
      <div className="question-dock-options">
        {currentQ.options.map((opt, optIdx) => {
          const active = picked.includes(opt.label);
          return (
            <button
              key={opt.label}
              type="button"
              disabled={isLocked}
              onClick={() => toggleOption(currentQ, opt.label)}
              style={{
                width: "100%",
                textAlign: "left",
                padding: "10px 13px",
                borderRadius: 11,
                border: active ? "1.5px solid var(--accent)" : "1px solid var(--border)",
                background: active ? "var(--accent-soft)" : "var(--bg)",
                cursor: isLocked ? "default" : "pointer",
                display: "flex",
                alignItems: "center",
                gap: 11,
                transition: "border-color 0.14s ease, background 0.14s ease",
              }}
            >
              <span
                className="mono"
                style={{
                  width: 22,
                  height: 22,
                  borderRadius: currentQ.multi_select ? 6 : "50%",
                  border: active ? "1.5px solid var(--accent)" : "1.5px solid var(--border-strong)",
                  background: active ? "var(--accent)" : "var(--surface)",
                  color: active ? "#fff" : "var(--ink-secondary)",
                  fontSize: 11.5,
                  fontWeight: 700,
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  flexShrink: 0,
                }}
              >
                {active ? <Check size={12} strokeWidth={3} /> : optIdx + 1}
              </span>
              <span style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0, flex: 1 }}>
                <span style={{ fontSize: 14, fontWeight: 600, color: "var(--ink)", lineHeight: 1.35 }}>
                  {opt.label}
                </span>
                {opt.description ? (
                  <span style={{ fontSize: 12.5, color: "var(--ink-secondary)", lineHeight: 1.4 }}>
                    {opt.description}
                  </span>
                ) : null}
              </span>
            </button>
          );
        })}
      </div>

      {/* Footer Actions */}
      {!isSingleImmediate && !submitted && (
        <div className="question-dock-footer">
          <span style={{ fontSize: 12.5, color: "var(--ink-secondary)" }}>
            {questions.length > 1
              ? `${answeredCount} of ${questions.length} answered · or type below`
              : "Or type your own answer below"}
          </span>
          <div className="question-dock-footer-actions" style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
            {safeIdx > 0 && (
              <button
                type="button"
                disabled={isLocked}
                onClick={() => setActiveIdx((i) => Math.max(0, i - 1))}
                style={{
                  padding: "7px 12px",
                  borderRadius: 9,
                  border: "1px solid var(--border-strong)",
                  background: "var(--surface)",
                  color: "var(--ink)",
                  fontSize: 13,
                  fontWeight: 600,
                  cursor: "pointer",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                }}
              >
                <ChevronLeft size={14} />
                Back
              </button>
            )}
            {safeIdx < questions.length - 1 && (
              <button
                type="button"
                disabled={isLocked}
                onClick={() => setActiveIdx((i) => Math.min(questions.length - 1, i + 1))}
                style={{
                  padding: "7px 12px",
                  borderRadius: 9,
                  border: "1px solid var(--border-strong)",
                  background: "var(--surface)",
                  color: "var(--ink)",
                  fontSize: 13,
                  fontWeight: 600,
                  cursor: "pointer",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                }}
              >
                Next
                <ChevronRight size={14} />
              </button>
            )}
            <button
              type="button"
              disabled={!hasAnySelection || disabled}
              onClick={handleApply}
              style={{
                padding: "8px 16px",
                borderRadius: 9,
                border: "none",
                background: hasAnySelection && !disabled ? "var(--ink)" : "#cfc9bc",
                color: "#fff",
                fontSize: 13,
                fontWeight: 600,
                cursor: hasAnySelection && !disabled ? "pointer" : "not-allowed",
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
              }}
            >
              Apply & Search
              <ArrowRight size={14} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
