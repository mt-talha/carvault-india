import { NextRequest } from "next/server";
import { proxyBackend } from "@/lib/proxy";

export async function GET(
  req: NextRequest,
  context: { params: Promise<{ sessionId: string }> }
) {
  const { sessionId } = await context.params;
  return proxyBackend(`/api/sessions/${encodeURIComponent(sessionId)}/shortlist`, {
    signal: req.signal,
  });
}

export async function PUT(
  req: NextRequest,
  context: { params: Promise<{ sessionId: string }> }
) {
  const { sessionId } = await context.params;
  const body = await req.text();
  return proxyBackend(`/api/sessions/${encodeURIComponent(sessionId)}/shortlist`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body,
    signal: req.signal,
  });
}
