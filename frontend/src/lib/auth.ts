export const AUTH_COOKIE_NAME = "carvault_session";
const TOKEN_TTL_MS = 7 * 24 * 60 * 60 * 1000;

export function getAccessEmail(): string {
  return (process.env.APP_ACCESS_EMAIL || "admin@carvault.com").trim().toLowerCase();
}

export function getAccessPassword(): string {
  return (process.env.APP_ACCESS_PASSWORD || "").trim();
}

function getSigningSecret(): string {
  return (process.env.AUTH_COOKIE_SECRET || process.env.APP_ACCESS_PASSWORD || "").trim();
}

async function hmacHex(secret: string, data: string): Promise<string> {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    "raw",
    enc.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(data));
  return Array.from(new Uint8Array(sig))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export function constantTimeEqual(a: string, b: string): boolean {
  const maxLen = Math.max(a.length, b.length, 1);
  let diff = a.length ^ b.length;
  for (let i = 0; i < maxLen; i++) {
    const ca = i < a.length ? a.charCodeAt(i) : 0;
    const cb = i < b.length ? b.charCodeAt(i) : 0;
    diff |= ca ^ cb;
  }
  return diff === 0;
}

export async function createSessionToken(): Promise<string> {
  const secret = getSigningSecret();
  const expiresAt = Date.now() + TOKEN_TTL_MS;
  const payload = `v1.${expiresAt}`;
  const sig = await hmacHex(secret, payload);
  return `${payload}.${sig}`;
}

export async function verifySessionToken(token: string | undefined): Promise<boolean> {
  if (!token) return false;
  const secret = getSigningSecret();
  if (!secret) return false;
  const parts = token.split(".");
  if (parts.length !== 3 || parts[0] !== "v1") return false;
  const expiresAt = Number(parts[1]);
  if (!Number.isFinite(expiresAt) || expiresAt < Date.now()) return false;
  const expectedSig = await hmacHex(secret, `${parts[0]}.${parts[1]}`);
  return constantTimeEqual(parts[2], expectedSig);
}
