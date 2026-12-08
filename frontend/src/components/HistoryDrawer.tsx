"use client";

import React, { useEffect } from "react";
import { History, MessageSquare, Trash2, X } from "lucide-react";
import { ChatHistorySummary } from "@/types/car";

interface HistoryDrawerProps {
  open: boolean;
  onClose: () => void;
  items: ChatHistorySummary[];
  loading: boolean;
  activeSessionId: string | null;
  onSelectSession: (sessionId: string) => void;
  onDeleteSession: (sessionId: string) => void;
}

/**
 * Slide-over Chat History drawer for resuming or deleting saved advisor threads.
 */
export function HistoryDrawer({
  open,
  onClose,
  items,
  loading,
  activeSessionId,
  onSelectSession,
  onDeleteSession,
}: HistoryDrawerProps) {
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
      aria-label="Chat History"
    >
      <aside className="drawer-panel drawer-panel-history" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <History size={16} color="var(--accent)" />
            <span style={{ fontWeight: 700, fontSize: 15 }}>Chat History</span>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close chat history">
            <X size={15} />
          </button>
        </div>

        <div className="drawer-body" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {loading ? (
            <div style={{ color: "var(--ink-secondary)", fontSize: 13, padding: 12 }}>Loading saved conversations...</div>
          ) : items.length === 0 ? (
            <div style={{ color: "var(--ink-secondary)", fontSize: 13, padding: 12, lineHeight: 1.5 }}>
              No saved conversations yet. Start a search with CarVault Advisor and it will appear here.
            </div>
          ) : (
            items.map((item) => {
              const isActive = item.session_id === activeSessionId;
              return (
                <div
                  key={item.session_id}
                  style={{
                    border: `1px solid ${isActive ? "var(--accent)" : "var(--border)"}`,
                    background: isActive ? "var(--accent-soft)" : "var(--bg)",
                    borderRadius: 10,
                    padding: "10px 12px",
                    display: "flex",
                    alignItems: "flex-start",
                    justifyContent: "space-between",
                    gap: 8,
                  }}
                >
                  <button
                    type="button"
                    onClick={() => onSelectSession(item.session_id)}
                    style={{
                      flex: 1,
                      minWidth: 0,
                      textAlign: "left",
                      background: "transparent",
                      border: "none",
                      padding: 0,
                      cursor: "pointer",
                      color: "inherit",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                        fontWeight: 700,
                        fontSize: 13.5,
                        color: "var(--ink)",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                      }}
                    >
                      <MessageSquare size={13} color="var(--accent)" style={{ flexShrink: 0 }} />
                      <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{item.title}</span>
                    </div>
                    {item.preview && (
                      <div
                        style={{
                          marginTop: 4,
                          fontSize: 12,
                          color: "var(--ink-secondary)",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {item.preview}
                      </div>
                    )}
                    <div className="mono" style={{ marginTop: 6, fontSize: 11, color: "var(--ink-secondary)" }}>
                      {item.turn_count} {item.turn_count === 1 ? "message" : "messages"} •{" "}
                      {new Date(item.updated_at).toLocaleString()}
                    </div>
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    onClick={() => onDeleteSession(item.session_id)}
                    title="Delete conversation"
                    aria-label={`Delete ${item.title}`}
                    style={{
                      border: "none",
                      background: "transparent",
                      color: "var(--ink-secondary)",
                      width: 28,
                      height: 28,
                    }}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              );
            })
          )}
        </div>
      </aside>
    </div>
  );
}
