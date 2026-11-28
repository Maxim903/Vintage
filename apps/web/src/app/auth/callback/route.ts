import { NextResponse, type NextRequest } from "next/server";
import { originePublique } from "@/lib/origine";
import { envServeur } from "@/lib/server/env";
import { supabaseServeur } from "@/lib/server/supabase";

/** Retour du lien de connexion envoyé par e-mail : ouverture de la session, puis l'application. */
export async function GET(request: NextRequest) {
  const base = originePublique(request.headers, envServeur().URL_APP);
  const code = request.nextUrl.searchParams.get("code");
  if (!code) return NextResponse.redirect(`${base}/connexion?erreur=lien`);
  const sb = await supabaseServeur();
  const { error } = await sb.auth.exchangeCodeForSession(code);
  if (error) return NextResponse.redirect(`${base}/connexion?erreur=lien`);
  return NextResponse.redirect(`${base}/cette-semaine`);
}
