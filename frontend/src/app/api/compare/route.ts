import { NextRequest } from "next/server";
import { proxyBackend } from "@/lib/proxy";

export async function POST(req: NextRequest) {
  const body = await req.text();
  return proxyBackend("/api/compare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    signal: req.signal,
  });
}
