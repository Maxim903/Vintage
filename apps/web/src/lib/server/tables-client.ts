/**
 * Liste blanche des tables et colonnes du dataset BigQuery `client` lisibles par l'application.
 * Doit rester cohérente avec warehouse/schemas/client/*.json (vérifié par les tests).
 */
export const TABLES_CLIENT = {
  client_page: ["tenant_id", "site_id", "page_url", "titre", "contenu_sha256", "statut_http", "vue_le"],
  client_page_notion: [
    "tenant_id",
    "site_id",
    "page_url",
    "notion_id",
    "article_id",
    "article_version_id",
    "score_rattachement",
    "methode",
    "citation",
    "modele_llm",
    "version_prompt",
    "detecte_le",
  ],
  client_trafic_page: [
    "tenant_id",
    "site_id",
    "page_url",
    "mois",
    "clics",
    "impressions",
    "position_moyenne",
    "recupere_le",
  ],
  client_alerte: [
    "alerte_id",
    "tenant_id",
    "site_id",
    "changement_id",
    "article_id",
    "page_url",
    "clics_90j",
    "priorite",
    "statut",
    "a_verifier",
    "score_rattachement",
    "date_effet",
    "cree_le",
    "email_envoye_le",
    "valeurs_perimees",
  ],
} as const;

export type TableClient = keyof typeof TABLES_CLIENT;
export type ColonneDe<T extends TableClient> = (typeof TABLES_CLIENT)[T][number];
