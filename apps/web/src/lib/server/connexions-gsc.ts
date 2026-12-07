import "server-only";
import { revocationGooglePossible } from "../searchconsole";
import type { supabaseService } from "./supabase-service";

/**
 * Peut-on révoquer chez Google le jeton d'une connexion sans couper d'autres connexions
 * actives du même compte Google (tous clients confondus) ? Lecture côté base, filtrée,
 * pour ne pas dépendre du plafond de lignes de Supabase.
 */
export async function revocationGoogleSansImpact(
  service: ReturnType<typeof supabaseService>,
  compte: string | null,
  connexionExclue: string,
): Promise<boolean> {
  let requete = service
    .from("connexions_search_console")
    .select("compte_google")
    .is("revoque_le", null)
    .neq("id", connexionExclue);
  // `compte` provient de compteGoogle() : caractères contrôlés, sans risque pour le filtre.
  if (compte !== null) requete = requete.or(`compte_google.is.null,compte_google.eq.${compte}`);
  const { data, error } = await requete.limit(1);
  if (error || !data) throw new Error("Lecture des connexions Search Console impossible");
  return revocationGooglePossible(compte, data as { compte_google: string | null }[]);
}
