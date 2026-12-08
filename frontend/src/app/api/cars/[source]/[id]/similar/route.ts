import { NextRequest } from "next/server";
import { proxyBackend } from "@/lib/proxy";

export async function GET(
  req: NextRequest,
  context: { params: Promise<{ source: string; id: string }> }
) {
  const { source, id } = await context.params;
  const qs = req.nextUrl.searchParams.toString();
  return proxyBackend(
    `/api/cars/${encodeURIComponent(source)}/${encodeURIComponent(id)}/similar${qs ? `?${qs}` : ""}`,
    { signal: req.signal }
  );
}
