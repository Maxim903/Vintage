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
  searchConsole: ConnexionGsc[];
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

export interface ConnexionGsc {
  id: string;
  site_id: string;
  propriete_gsc: string;
  connecte_le: string;
  revoque_le: string | null;
}

export const MESSAGES_GSC: Record<string, { texte: string; erreur: boolean }> = {
  ok: { texte: "Search Console connectée (lecture seule). Le trafic sera récupéré cette nuit.", erreur: false },
  revoque: { texte: "Accès Search Console révoqué et jeton supprimé.", erreur: false },
  revoque_partage: {
    texte:
      "Connexion supprimée et jeton détruit. L'autorisation Google est conservée car d'autres sites l'utilisent avec le même compte Google.",
    erreur: false,
  },
  echec_revocation: {
    texte: "Google n'a pas confirmé la révocation : l'accès est conservé. Réessayez dans quelques instants.",
    erreur: true,
  },
  refuse: { texte: "Connexion annulée depuis Google.", erreur: true },
  securite: { texte: "Connexion refusée : la demande a expiré ou n'est pas valide. Réessayez.", erreur: true },
  portee: { texte: "Connexion refusée : seul l'accès en lecture seule est accepté.", erreur: true },
  propriete: { texte: "Aucune propriété Search Console vérifiée ne correspond à ce site sur ce compte Google.", erreur: true },
  echec: { texte: "La connexion n'a pas pu être enregistrée. Réessayez.", erreur: true },
  interdit: { texte: "Réservé au propriétaire du compte.", erreur: true },
  site: { texte: "Site introuvable.", erreur: true },
};
