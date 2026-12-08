"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, Eye, EyeOff, Lock, Mail } from "lucide-react";
import { BrandMark } from "@/components/BrandMark";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !password.trim() || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        setError(data.error || "Invalid credentials");
        return;
      }
      router.replace("/");
      router.refresh();
    } catch {
      setError("Network error. Please try again.");
    } finally {
      setSubmitting(false);
    }
  };

  const canSubmit = Boolean(email.trim() && password.trim() && !submitting);

  return (
    <main className="login-shell">
      <div
        style={{
          width: "100%",
          maxWidth: 420,
          background: "var(--surface)",
          border: "1px solid var(--border)",
          borderRadius: 20,
          padding: "32px 28px",
          boxShadow: "0 14px 40px rgba(17, 19, 21, 0.06)",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: 20,
        }}
      >
        <BrandMark size={46} variant="mark" />

        <div style={{ textAlign: "center" }}>
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              fontSize: 11,
              fontWeight: 700,
              letterSpacing: "0.08em",
              textTransform: "uppercase",
              color: "var(--accent)",
              marginBottom: 6,
            }}
          >
            <Lock size={12} />
            Private Showroom Access
          </div>
          <h1 style={{ margin: 0, fontSize: 24, fontWeight: 700, letterSpacing: "-0.02em" }}>
            CarVault India
          </h1>
          <p style={{ margin: "6px 0 0", fontSize: 14, color: "var(--ink-secondary)", lineHeight: 1.5 }}>
            Sign in with your showroom credentials to access the AI advisor and inventory.
          </p>
        </div>

        <form onSubmit={handleSubmit} style={{ width: "100%", display: "flex", flexDirection: "column", gap: 12 }}>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              background: "var(--bg)",
              border: error ? "1.5px solid #c62828" : "1px solid var(--border-strong)",
              borderRadius: 11,
              padding: "0 12px",
            }}
          >
            <Mail size={15} color="var(--ink-secondary)" style={{ flexShrink: 0 }} />
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="admin@carvault.com"
              autoComplete="username"
              autoFocus
              style={{
                flex: 1,
                border: "none",
                outline: "none",
                background: "transparent",
                padding: "12px 2px",
                fontSize: 14.5,
                color: "var(--ink)",
              }}
            />
          </div>

          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              background: "var(--bg)",
              border: error ? "1.5px solid #c62828" : "1px solid var(--border-strong)",
              borderRadius: 11,
              padding: "0 12px",
            }}
          >
            <Lock size={15} color="var(--ink-secondary)" style={{ flexShrink: 0 }} />
            <input
              type={showPw ? "text" : "password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="32-character password"
              autoComplete="current-password"
              style={{
                flex: 1,
                border: "none",
                outline: "none",
                background: "transparent",
                padding: "12px 2px",
                fontSize: 14.5,
                color: "var(--ink)",
              }}
            />
            <button
              type="button"
              onClick={() => setShowPw((v) => !v)}
              aria-label={showPw ? "Hide password" : "Show password"}
              style={{
                background: "transparent",
                border: "none",
                cursor: "pointer",
                color: "var(--ink-secondary)",
                padding: 4,
                display: "inline-flex",
              }}
            >
              {showPw ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>

          {error && (
            <div style={{ fontSize: 13, color: "#b71c1c", fontWeight: 600, paddingLeft: 2 }}>
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={!canSubmit}
            style={{
              width: "100%",
              padding: "12px 16px",
              borderRadius: 11,
              border: "none",
              background: canSubmit ? "var(--ink)" : "#cfc9bc",
              color: "#fff",
              fontSize: 14.5,
              fontWeight: 700,
              cursor: canSubmit ? "pointer" : "not-allowed",
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              gap: 8,
              marginTop: 2,
            }}
          >
            {submitting ? "Signing in..." : "Sign In"}
            {!submitting && <ArrowRight size={15} />}
          </button>
        </form>
      </div>
    </main>
  );
}
