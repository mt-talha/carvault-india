import { NextRequest } from "next/server";
import { BACKEND_URL, backendHeaders } from "@/lib/proxy";

export async function POST(req: NextRequest) {
  const body = await req.text();
  const headers = backendHeaders({ "Content-Type": "application/json" });
  const apiKey = process.env.ANTHROPIC_API_KEY || process.env.GEMINI_API_KEY;
  if (apiKey) {
    headers["X-API-Key"] = apiKey;
  }

  let upstream: Response;
  try {
    upstream = await fetch(`${BACKEND_URL}/api/chat`, {
      method: "POST",
      headers,
      body,
      cache: "no-store",
      signal: req.signal,
    });
  } catch (err) {
    return new Response(`Upstream connection failed: ${String(err)}`, { status: 502 });
  }

  if (!upstream.ok || !upstream.body) {
    const errText = await upstream.text().catch(() => "Backend error");
    return new Response(errText, { status: upstream.status || 502 });
  }

  return new Response(upstream.body, {
    status: 200,
    headers: {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
    },
  });
}
