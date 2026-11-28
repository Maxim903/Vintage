/** Données de l'écran « Compte » (types et libellés, logique pure). */

export interface SiteCompte {
  id: string;
  url_racine: string;
  sitemap_url: string;
  dernier_crawl_le: string | null;
}
export interface AbonnementCompte {
  site_id: string | null;
  statut: string;
  fin_periode: string | null;
  annule_fin_periode: boolean;
}
export interface DonneesCompte {
  sites: SiteCompte[];
  abonnements: AbonnementCompte[];
  quotas: { sites_max: number; pages_max: number; budget_llm_eur_mois: number } | null;
  sitesAutorises: number;
  consommation: { pages_suivies: number; cout_llm_eur: number } | null;
  searchConsole: { site_id: string; propriete_gsc: string; revoque_le: string | null }[];
}

export const LIBELLES_ABONNEMENT: Record<string, string> = {
  active: "Actif",
  trialing: "Essai",
  past_due: "Paiement en retard",
  unpaid: "Impayé",
  canceled: "Résilié",
  incomplete: "Paiement à finaliser",
  incomplete_expired: "Expiré",
  paused: "En pause",
};

export const ACTIFS = new Set(["active", "trialing", "past_due"]);

export function abonnementDuSite(site: SiteCompte, abos: AbonnementCompte[]): AbonnementCompte | null {
  const duSite = abos.filter((a) => a.site_id === site.id);
  return duSite.find((a) => ACTIFS.has(a.statut)) ?? duSite[0] ?? null;
}
