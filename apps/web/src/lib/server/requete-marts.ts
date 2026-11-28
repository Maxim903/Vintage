/**
 * Requêtes sur le dataset partagé `marts` (corpus public : pas de donnée client).
 * Tables et colonnes sur liste blanche, valeurs en paramètres.
 */
export const TABLES_MARTS = {
  changement_article: [
    "changement_id",
    "article_id",
    "num",
    "version_avant_id",
    "version_apres_id",
    "type",
    "date_publication",
    "date_effet",
    "diff_resume",
  ],
  dim_article_version: ["version_id", "article_id", "num", "etat", "date_debut", "date_fin", "texte"],
  dim_notion: ["notion_id", "libelle", "situation_de_vie"],
  fait_extraction: [
    "notion_id",
    "article_version_id",
    "score_confiance",
    "modele_llm",
    "version_prompt",
    "extrait_le",
    "statut_validation",
  ],
} as const;

export type TableMarts = keyof typeof TABLES_MARTS;

export function preparerRequeteMarts<T extends TableMarts>(
  projet: string,
  table: T,
  colonneId: (typeof TABLES_MARTS)[T][number],
  ids: readonly string[],
): { query: string; params: { ids: string[] } } {
  if (!(table in TABLES_MARTS)) throw new Error(`Table non autorisée : ${String(table)}`);
  if (!(TABLES_MARTS[table] as readonly string[]).includes(colonneId)) {
    throw new Error(`Colonne non autorisée : ${colonneId}`);
  }
  if (!/^[a-z][a-z0-9-]{4,28}[a-z0-9]$/.test(projet)) throw new Error("Projet invalide");
  const uniques = [...new Set(ids)].slice(0, 1000);
  return {
    query:
      `SELECT ${TABLES_MARTS[table].join(", ")} FROM \`${projet}.marts.${table}\`` +
      ` WHERE ${colonneId} IN UNNEST(@ids)`,
    params: { ids: uniques },
  };
}
