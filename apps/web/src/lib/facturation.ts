/**
 * Traitement des webhooks Stripe (logique pure, testée sans réseau).
 *
 * - Idempotence : chaque événement est enregistré ; un événement déjà traité est ignoré.
 * - Ordre : l'état d'un abonnement porte la date de l'événement appliqué ; un événement
 *   plus ancien est ignoré en base (Stripe ne garantit pas l'ordre de livraison).
 * - Rattachement au client : uniquement via les métadonnées posées par notre serveur
 *   au moment du Checkout (tenant_id, site_id), jamais via une saisie du navigateur.
 */

export const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Sous-ensemble des objets Stripe utilisés (structure de l'API Stripe). */
export interface AbonnementStripe {
  id: string;
  customer: string | { id: string };
  status: string;
  cancel_at_period_end: boolean;
  metadata: Record<string, string>;
  items: { data: { price: { id: string }; quantity?: number; current_period_end?: number }[] };
}

export interface SessionCheckoutStripe {
  id: string;
  mode: string;
  customer: string | { id: string } | null;
  metadata: Record<string, string> | null;
}

export interface EvenementStripe {
  id: string;
  type: string;
  created: number;
  data: { object: unknown };
}

export interface ParamsAbonnement {
  subscription: string;
  tenant: string;
  site: string | null;
  statut: string;
  prix: string | null;
  quantite: number;
  finPeriode: string | null;
  annuleFinPeriode: boolean;
  evenementCree: number;
}

/** Accès à la base, réservé au rôle service (implémenté par des fonctions Supabase). */
export interface DepotFacturation {
  recevoir(eventId: string, type: string): Promise<boolean>;
  marquerTraite(eventId: string): Promise<void>;
  lierClient(tenant: string, customer: string): Promise<void>;
  appliquerAbonnement(p: ParamsAbonnement): Promise<boolean>;
  /** Le site existe-t-il encore (tous tenants confondus) ? */
  siteExiste(site: string): Promise<boolean>;
  /** Résiliation immédiate chez Stripe (idempotente). */
  resilierChezStripe(subscription: string): Promise<void>;
}

export type Resultat =
  | { statut: "traite"; detail: string }
  | { statut: "deja_traite" }
  | { statut: "ignore"; detail: string };

const idDe = (x: string | { id: string } | null): string | null =>
  x == null ? null : typeof x === "string" ? x : x.id;

export function mapperAbonnement(abo: AbonnementStripe, evenementCree: number): ParamsAbonnement {
  const tenant = abo.metadata?.tenant_id;
  if (!tenant || !UUID.test(tenant)) {
    throw new Error(`Abonnement ${abo.id} sans tenant_id valide dans ses métadonnées`);
  }
  const site = abo.metadata?.site_id;
  const item = abo.items?.data?.[0];
  // Depuis les versions récentes de l'API, la fin de période est portée par les éléments.
  const fins = (abo.items?.data ?? [])
    .map((i) => i.current_period_end)
    .filter((x): x is number => typeof x === "number");
  return {
    subscription: abo.id,
    tenant,
    site: site && UUID.test(site) ? site : null,
    statut: abo.status,
    prix: item?.price?.id ?? null,
    quantite: item?.quantity ?? 1,
    finPeriode: fins.length ? new Date(Math.min(...fins) * 1000).toISOString() : null,
    annuleFinPeriode: !!abo.cancel_at_period_end,
    evenementCree,
  };
}

/** Statuts d'un abonnement qui facture ou va facturer. */
const EN_COURS = new Set(["active", "trialing", "past_due", "incomplete", "unpaid", "paused"]);

const EVENEMENTS_ABONNEMENT = new Set([
  "customer.subscription.created",
  "customer.subscription.updated",
  "customer.subscription.deleted",
  "customer.subscription.paused",
  "customer.subscription.resumed",
]);

export async function traiterEvenement(
  evt: EvenementStripe,
  depot: DepotFacturation,
): Promise<Resultat> {
  if (!(await depot.recevoir(evt.id, evt.type))) return { statut: "deja_traite" };

  let resultat: Resultat;
  if (evt.type === "checkout.session.completed") {
    const s = evt.data.object as SessionCheckoutStripe;
    const tenant = s.metadata?.tenant_id;
    const customer = idDe(s.customer);
    if (s.mode !== "subscription" || !tenant || !UUID.test(tenant) || !customer) {
      resultat = { statut: "ignore", detail: "session sans abonnement ou sans tenant" };
    } else {
      await depot.lierClient(tenant, customer);
      resultat = { statut: "traite", detail: "client lié" };
    }
  } else if (EVENEMENTS_ABONNEMENT.has(evt.type)) {
    const params = mapperAbonnement(evt.data.object as AbonnementStripe, evt.created);
    // Site supprimé pendant que le paiement se finalisait (Checkout terminé, webhook pas
    // encore reçu) : l'abonnement est résilié plutôt que de facturer un site disparu.
    const orphelin =
      params.site !== null && EN_COURS.has(params.statut) && !(await depot.siteExiste(params.site));
    if (orphelin) await depot.resilierChezStripe(params.subscription);
    const applique = await depot.appliquerAbonnement(params);
    resultat = orphelin
      ? { statut: "traite", detail: "abonnement d'un site supprimé : résilié" }
      : applique
        ? { statut: "traite", detail: "abonnement mis à jour" }
        : { statut: "ignore", detail: "événement plus ancien que l'état connu" };
  } else {
    resultat = { statut: "ignore", detail: `type non géré : ${evt.type}` };
  }
  // Marqué traité seulement après succès : une erreur laisse Stripe relivrer l'événement.
  await depot.marquerTraite(evt.id);
  return resultat;
}

/** Statuts Stripe d'un abonnement terminé : rien à résilier. */
const TERMINES = new Set(["canceled", "incomplete_expired"]);

/**
 * Abonnements Stripe à résilier lorsqu'un site est supprimé : ceux qui portent ce site dans
 * leurs métadonnées (posées au Checkout) ou que la base rattache à ce site, sauf ceux déjà
 * terminés. Sans cette résiliation, le client resterait facturé pour un site supprimé.
 */
export function abonnementsDuSiteAResilier(
  chezStripe: readonly { id: string; status: string; metadata?: Record<string, string> | null }[],
  siteId: string,
  connusEnBase: readonly string[],
): string[] {
  const enBase = new Set(connusEnBase);
  return chezStripe
    .filter((a) => !TERMINES.has(a.status) && (a.metadata?.site_id === siteId || enBase.has(a.id)))
    .map((a) => a.id);
}
