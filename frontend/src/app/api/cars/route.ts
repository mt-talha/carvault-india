import { NextRequest } from "next/server";
import { proxyBackend } from "@/lib/proxy";

export async function GET(req: NextRequest) {
  const qs = req.nextUrl.searchParams.toString();
  return proxyBackend(`/api/cars${qs ? `?${qs}` : ""}`, { signal: req.signal });
}
