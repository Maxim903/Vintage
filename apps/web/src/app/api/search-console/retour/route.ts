import { randomUUID } from "node:crypto";
import { NextResponse, type NextRequest } from "next/server";
import { lireSigne } from "@/lib/cookie-signe";
import {
  COOKIE_GSC,
  choisirPropriete,
  porteeAcceptable,
  verifierRetour,
  type CookieDemande,
} from "@/lib/searchconsole";
import { deposerJeton, supprimerJeton } from "@/lib/server/coffre-jetons";
import { exiger } from "@/lib/server/env";
import { echangerCode, listerProprietes, revoquerChezGoogle } from "@/lib/server/google-oauth";
import { supabaseService } from "@/lib/server/supabase-service";
import { tenantCourant } from "@/lib/server/tenant";

export const dynamic = "force-dynamic";

/** Retour de Google : vérifications, chiffrement du jeton, enregistrement de la connexion. */
export async function GET(request: NextRequest) {
  const base = exiger("URL_APP");
  const fin = (code: string) => {
    const r = NextResponse.redirect(new URL(`/compte?gsc=${code}`, base));
    r.cookies.delete({ name: COOKIE_GSC, path: "/api/search-console" });
    return r;
  };
  const q = request.nextUrl.searchParams;
  if (q.get("error")) return fin("refuse");

  const demande = verifierRetour(
    lireSigne<CookieDemande>(request.cookies.get(COOKIE_GSC)?.value, exiger("SECRET_COOKIE")),
    q.get("state"),
  );
  if ("erreur" in demande) return fin("securite");
  const ctx = await tenantCourant();
  // La demande doit revenir dans la session et le compte qui l'ont émise.
  if (!ctx || ctx.tenantId !== demande.tenantId || ctx.role !== "proprietaire") return fin("securite");

  const jetons = await echangerCode(
    q.get("code") ?? "",
    demande.verifier,
    `${base}/api/search-console/retour`,
  ).catch(() => null);
  if (!jetons?.refresh_token) return fin("echec");
  if (!porteeAcceptable(jetons.scope)) {
    await revoquerChezGoogle(jetons.refresh_token);
    return fin("portee");
  }

  const service = supabaseService();
  const { data: site } = await service
    .from("sites")
    .select("id, url_racine")
    .eq("id", demande.siteId)
    .eq("tenant_id", demande.tenantId)
    .maybeSingle();
  const propriete = site
    ? choisirPropriete(await listerProprietes(jetons.access_token), site.url_racine)
    : null;
  if (!site || !propriete) {
    await revoquerChezGoogle(jetons.refresh_token);
    return fin("propriete");
  }

  // Remplace une éventuelle connexion précédente du site : son secret est supprimé. L'ancien
  // jeton n'est PAS révoqué chez Google : la révocation porte sur toute l'autorisation du
  // compte Google, elle invaliderait aussi le jeton qui vient d'être obtenu.
  const { data: ancienne } = await service
    .from("connexions_search_console")
    .select("id, secret_ref, revoque_le")
    .eq("site_id", site.id)
    .maybeSingle();
  if (ancienne) {
    if (!ancienne.revoque_le && ancienne.secret_ref.includes("/secrets/gsc-")) {
      await supprimerJeton(ancienne.secret_ref).catch(() => undefined);
    }
    await service.from("connexions_search_console").delete().eq("id", ancienne.id);
  }

  const id = randomUUID();
  const reference = await deposerJeton(id, jetons.refresh_token).catch(() => null);
  if (!reference) {
    // Jeton non conservé : il est révoqué plutôt que laissé valide chez Google.
    await revoquerChezGoogle(jetons.refresh_token).catch(() => undefined);
    return fin("echec");
  }
  const { error } = await service.from("connexions_search_console").insert({
    id,
    tenant_id: demande.tenantId,
    site_id: site.id,
    propriete_gsc: propriete,
    secret_ref: reference,
  });
  if (error) {
    await supprimerJeton(reference).catch(() => undefined);
    await revoquerChezGoogle(jetons.refresh_token);
    return fin("echec");
  }
  return fin("ok");
}
