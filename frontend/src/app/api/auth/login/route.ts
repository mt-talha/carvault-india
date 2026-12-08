import { NextRequest, NextResponse } from "next/server";
import {
  AUTH_COOKIE_NAME,
  constantTimeEqual,
  createSessionToken,
  getAccessEmail,
  getAccessPassword,
} from "@/lib/auth";

const WINDOW_MS = 10 * 60 * 1000;
const MAX_ATTEMPTS = 10;
const attemptsByIp = new Map<string, number[]>();

function getClientIp(req: NextRequest): string {
  const cf = req.headers.get("cf-connecting-ip")?.trim();
  if (cf) return cf;
  const xff = req.headers.get("x-forwarded-for");
  if (xff) {
    const first = xff.split(",")[0]?.trim();
    if (first) return first;
  }
  return req.headers.get("x-real-ip")?.trim() || "local";
}

function pruneStaleAttempts(now: number): void {
  if (attemptsByIp.size < 256) return;
  for (const [k, list] of attemptsByIp.entries()) {
    const recent = list.filter((ts) => now - ts < WINDOW_MS);
    if (recent.length === 0) attemptsByIp.delete(k);
    else attemptsByIp.set(k, recent);
  }
}

function isRateLimited(ip: string): boolean {
  const now = Date.now();
  pruneStaleAttempts(now);
  const recent = (attemptsByIp.get(ip) || []).filter((ts) => now - ts < WINDOW_MS);
  if (recent.length === 0) {
    attemptsByIp.delete(ip);
    return false;
  }
  attemptsByIp.set(ip, recent);
  return recent.length >= MAX_ATTEMPTS;
}

function recordFailure(ip: string): void {
  const now = Date.now();
  pruneStaleAttempts(now);
  const recent = (attemptsByIp.get(ip) || []).filter((ts) => now - ts < WINDOW_MS);
  recent.push(now);
  attemptsByIp.set(ip, recent);
}

export async function POST(req: NextRequest) {
  const expectedEmail = getAccessEmail();
  const expectedPassword = getAccessPassword();
  if (!expectedPassword) {
    return NextResponse.json({ ok: true, authEnabled: false });
  }

  const ip = getClientIp(req);
  if (isRateLimited(ip)) {
    return NextResponse.json(
      { error: "Too many failed attempts. Try again in 10 minutes." },
      { status: 429 }
    );
  }

  let email = "";
  let submitted = "";
  try {
    const body = await req.json();
    email = typeof body?.email === "string" ? body.email.trim().toLowerCase() : "";
    submitted = typeof body?.password === "string" ? body.password.trim() : "";
  } catch {
    return NextResponse.json({ error: "Invalid request" }, { status: 400 });
  }

  const emailOk = Boolean(email) && constantTimeEqual(email, expectedEmail);
  const passwordOk = Boolean(submitted) && constantTimeEqual(submitted, expectedPassword);
  if (!emailOk || !passwordOk) {
    recordFailure(ip);
    return NextResponse.json({ error: "Invalid email or password" }, { status: 401 });
  }

  attemptsByIp.delete(ip);
  const token = await createSessionToken();
  const isHttps = req.headers.get("x-forwarded-proto") === "https" || req.url.startsWith("https://");

  const res = NextResponse.json({ ok: true, authEnabled: true });
  res.cookies.set(AUTH_COOKIE_NAME, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: isHttps,
    path: "/",
    maxAge: 7 * 24 * 60 * 60,
  });
  return res;
}
