import { NextResponse, type NextRequest } from "next/server";
import { UUID } from "@/lib/facturation";
import { signer } from "@/lib/cookie-signe";
import {
  COOKIE_GSC,
  nouvelleDemande,
  urlAutorisation,
  type CookieDemande,
} from "@/lib/searchconsole";
import { exiger } from "@/lib/server/env";
import { supabaseServeur } from "@/lib/server/supabase";
import { tenantCourant } from "@/lib/server/tenant";

export const dynamic = "force-dynamic";

/** Démarre la connexion Search Console d'un site (propriétaire du compte uniquement). */
export async function GET(request: NextRequest) {
  const base = exiger("URL_APP");
  const ctx = await tenantCourant();
  if (!ctx) return NextResponse.redirect(new URL("/connexion", base));
  if (ctx.role !== "proprietaire") return NextResponse.redirect(new URL("/compte?gsc=interdit", base));
  const siteId = request.nextUrl.searchParams.get("site_id") ?? "";
  if (!UUID.test(siteId)) return NextResponse.redirect(new URL("/compte?gsc=site", base));
  const sb = await supabaseServeur();
  const { data: site } = await sb
    .from("sites")
    .select("id")
    .eq("id", siteId)
    .eq("tenant_id", ctx.tenantId)
    .maybeSingle();
  if (!site) return NextResponse.redirect(new URL("/compte?gsc=site", base));

  const d = nouvelleDemande();
  const cookie: CookieDemande = {
    state: d.state,
    verifier: d.verifier,
    tenantId: ctx.tenantId,
    siteId,
    expire: Date.now() + 10 * 60_000,
  };
  const reponse = NextResponse.redirect(
    urlAutorisation({
      clientId: exiger("GOOGLE_OAUTH_CLIENT_ID"),
      redirectUri: `${base}/api/search-console/retour`,
      state: d.state,
      challenge: d.challenge,
    }),
  );
  reponse.cookies.set(COOKIE_GSC, signer(cookie, exiger("SECRET_COOKIE")), {
    httpOnly: true,
    secure: true,
    sameSite: "lax",
    path: "/api/search-console",
    maxAge: 600,
  });
  return reponse;
}
