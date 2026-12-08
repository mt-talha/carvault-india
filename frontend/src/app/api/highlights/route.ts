import { NextRequest } from "next/server";
import { proxyBackend } from "@/lib/proxy";

export async function GET(req: NextRequest) {
  const qs = req.nextUrl.searchParams.toString();
  return proxyBackend(`/api/highlights${qs ? `?${qs}` : ""}`, { signal: req.signal });
}
