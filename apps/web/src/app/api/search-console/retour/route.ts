import { randomUUID } from "node:crypto";
import { NextResponse, type NextRequest } from "next/server";
import { lireSigne } from "@/lib/cookie-signe";
import {
  COOKIE_GSC,
  choisirPropriete,
  compteGoogle,
  porteeAcceptable,
  verifierRetour,
  type CookieDemande,
} from "@/lib/searchconsole";
import { deposerJeton, lireJeton, secretIntrouvable, supprimerJeton } from "@/lib/server/coffre-jetons";
import { revocationGoogleSansImpact } from "@/lib/server/connexions-gsc";
import { exiger } from "@/lib/server/env";
import { echangerCode, listerProprietes, revoquerChezGoogle } from "@/lib/server/google-oauth";
import { supabaseService } from "@/lib/server/supabase-service";
import { tenantCourant } from "@/lib/server/tenant";

export const dynamic = "force-dynamic";

/** Identifiant qu'aucune connexion ne porte : « toutes les connexions actives comptent ». */
const AUCUNE_CONNEXION = "00000000-0000-0000-0000-000000000000";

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
  const refresh = jetons.refresh_token;
  const compte = compteGoogle(jetons.id_token);
  const service = supabaseService();
  // Jeton abandonné : révoqué chez Google, sauf si d'autres connexions actives du même
  // compte Google en dépendent (la révocation couperait toute l'autorisation du compte).
  const abandonner = async () => {
    const sansImpact = await revocationGoogleSansImpact(service, compte, AUCUNE_CONNEXION).catch(
      () => false,
    );
    if (sansImpact) await revoquerChezGoogle(refresh).catch(() => undefined);
  };
  if (!porteeAcceptable(jetons.scope)) {
    await abandonner();
    return fin("portee");
  }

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
    await abandonner();
    return fin("propriete");
  }

  // Remplace une éventuelle connexion précédente du site : son secret est supprimé, et son
  // jeton révoqué chez Google si plus aucune connexion n'en dépend. Même compte Google que
  // la nouvelle connexion : pas de révocation, elle invaliderait le jeton qui vient d'arriver.
  const { data: ancienne } = await service
    .from("connexions_search_console")
    .select("id, secret_ref, revoque_le, compte_google")
    .eq("site_id", site.id)
    .maybeSingle();
  if (ancienne) {
    if (!ancienne.revoque_le && ancienne.secret_ref.includes("/secrets/gsc-")) {
      const ancienCompte = (ancienne.compte_google as string | null) ?? null;
      if (ancienCompte !== null && ancienCompte !== compte) {
        const sansImpact = await revocationGoogleSansImpact(service, ancienCompte, ancienne.id).catch(
          () => false,
        );
        if (sansImpact) {
          const revoque = await lireJeton(ancienne.secret_ref, ancienne.id)
            .then(revoquerChezGoogle)
            .then(() => true)
            .catch((e: unknown) => secretIntrouvable(e)); // secret déjà absent : rien à révoquer
          if (!revoque) {
            // Ancienne connexion conservée intacte (révocation possible plus tard) ; la
            // nouvelle est abandonnée : l'utilisateur réessaiera.
            await abandonner();
            return fin("echec_revocation");
          }
        }
      }
      await supprimerJeton(ancienne.secret_ref).catch(() => undefined);
    }
    await service.from("connexions_search_console").delete().eq("id", ancienne.id);
  }

  const id = randomUUID();
  const reference = await deposerJeton(id, refresh).catch(() => null);
  if (!reference) {
    // Jeton non conservé : il est révoqué plutôt que laissé valide chez Google.
    await abandonner();
    return fin("echec");
  }
  const { error } = await service.from("connexions_search_console").insert({
    id,
    tenant_id: demande.tenantId,
    site_id: site.id,
    propriete_gsc: propriete,
    compte_google: compte,
    secret_ref: reference,
  });
  if (error) {
    await supprimerJeton(reference).catch(() => undefined);
    await abandonner();
    return fin("echec");
  }
  return fin("ok");
}
