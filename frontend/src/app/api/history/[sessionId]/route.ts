import { NextRequest } from "next/server";
import { proxyBackend } from "@/lib/proxy";

export async function GET(
  req: NextRequest,
  context: { params: Promise<{ sessionId: string }> }
) {
  const { sessionId } = await context.params;
  return proxyBackend(`/api/history/${encodeURIComponent(sessionId)}`, { signal: req.signal });
}

export async function DELETE(
  req: NextRequest,
  context: { params: Promise<{ sessionId: string }> }
) {
  const { sessionId } = await context.params;
  return proxyBackend(`/api/history/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
    signal: req.signal,
  });
}
