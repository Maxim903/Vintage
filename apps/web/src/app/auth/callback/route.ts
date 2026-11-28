import { NextResponse, type NextRequest } from "next/server";
import { supabaseServeur } from "@/lib/server/supabase";

export async function GET(request: NextRequest) {
  const code = request.nextUrl.searchParams.get("code");
  if (code) {
    const sb = await supabaseServeur();
    await sb.auth.exchangeCodeForSession(code);
  }
  return NextResponse.redirect(new URL("/cette-semaine", request.url));
}
