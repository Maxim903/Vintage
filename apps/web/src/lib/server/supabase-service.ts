import "server-only";
import { createClient } from "@supabase/supabase-js";
import type { DepotFacturation } from "../facturation";
import { envServeur, exiger } from "./env";

/**
 * Client Supabase « service » : contourne la RLS. Réservé aux traitements serveur qui ne
 * dépendent pas d'une session utilisateur (webhook Stripe). Jamais utilisé pour une page.
 */
export function supabaseService() {
  return createClient(envServeur().NEXT_PUBLIC_SUPABASE_URL, exiger("SUPABASE_SERVICE_ROLE_KEY"), {
    auth: { persistSession: false, autoRefreshToken: false },
  });
}

export function depotFacturation(): DepotFacturation {
  const sb = supabaseService();
  const verifier = <T>(r: { data: T; error: { message: string } | null }): T => {
    if (r.error) throw new Error(r.error.message);
    return r.data;
  };
  return {
    recevoir: async (id, type) =>
      verifier(await sb.rpc("stripe_recevoir_evenement", { p_event_id: id, p_type: type })) as boolean,
    marquerTraite: async (id) => {
      verifier(await sb.rpc("stripe_marquer_traite", { p_event_id: id }));
    },
    lierClient: async (tenant, customer) => {
      verifier(await sb.rpc("stripe_lier_client", { p_tenant: tenant, p_customer: customer }));
    },
    appliquerAbonnement: async (p) =>
      verifier(
        await sb.rpc("stripe_appliquer_abonnement", {
          p_subscription: p.subscription,
          p_tenant: p.tenant,
          p_site: p.site,
          p_statut: p.statut,
          p_prix: p.prix,
          p_quantite: p.quantite,
          p_fin_periode: p.finPeriode,
          p_annule_fin_periode: p.annuleFinPeriode,
          p_evenement_cree: p.evenementCree,
        }),
      ) as boolean,
  };
}
