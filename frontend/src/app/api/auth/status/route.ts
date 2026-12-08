import { NextResponse } from "next/server";
import { getAccessPassword } from "@/lib/auth";

export async function GET() {
  return NextResponse.json({ authEnabled: Boolean(getAccessPassword()) });
}
