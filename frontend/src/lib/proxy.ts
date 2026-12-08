import { NextResponse } from "next/server";

export const BACKEND_URL = process.env.BACKEND_URL || "http://127.0.0.1:8100";

export function backendHeaders(extra?: Record<string, string>): Record<string, string> {
  const headers: Record<string, string> = { ...(extra || {}) };
  const secret = process.env.INTERNAL_API_SECRET?.trim();
  if (secret) {
    headers["X-Internal-Secret"] = secret;
  }
  return headers;
}

export async function proxyBackend(
  path: string,
  init: RequestInit = {}
): Promise<NextResponse> {
  try {
    const extraHeaders =
      init.headers && !(init.headers instanceof Headers) && !Array.isArray(init.headers)
        ? (init.headers as Record<string, string>)
        : undefined;
    const upstream = await fetch(`${BACKEND_URL}${path}`, {
      ...init,
      cache: "no-store",
      headers: backendHeaders(extraHeaders),
    });
    const text = await upstream.text();
    return new NextResponse(text, {
      status: upstream.status,
      headers: {
        "Content-Type": upstream.headers.get("Content-Type") || "application/json",
      },
    });
  } catch (err) {
    return NextResponse.json(
      { error: `Backend unreachable: ${String(err)}` },
      { status: 502 }
    );
  }
}
