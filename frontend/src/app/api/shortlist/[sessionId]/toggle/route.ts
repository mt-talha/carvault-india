import { NextRequest } from "next/server";
import { proxyBackend } from "@/lib/proxy";

export async function POST(
  req: NextRequest,
  context: { params: Promise<{ sessionId: string }> }
) {
  const { sessionId } = await context.params;
  const body = await req.text();
  return proxyBackend(`/api/sessions/${encodeURIComponent(sessionId)}/shortlist/toggle`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    signal: req.signal,
  });
}
