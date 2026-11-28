import "server-only";
import type { AlerteVue } from "../alertes";

/**
 * Mode démonstration : données factices pour vérifier l'interface en local.
 * Actif uniquement avec `next dev` ET VLI_DEMO=1 ; impossible en production.
 */
export function modeDemo(): boolean {
  return process.env.NODE_ENV === "development" && process.env.VLI_DEMO === "1";
}

export const TENANT_DEMO = "00000000-0000-4000-8000-000000000000";

const CHANGEMENT = {
  changement_id: "c1",
  num: "L1221-19",
  type: "MODIFICATION",
  version_avant_id: "LEGIARTI000006901112",
  version_apres_id: "LEGIARTI000099999999",
  date_publication: "2026-11-27",
  date_effet: "2027-01-01",
  diff_resume: "Rédaction modifiée : 7 mot(s) ajouté(s), 1 mot(s) supprimé(s).",
};

export const ALERTES_DEMO: AlerteVue[] = [
  ["https://exemple-juridique.fr/periode-essai-cdi", 1840, false, 1],
  ["https://exemple-juridique.fr/rupture-periode-essai", 655, false, 0.9],
  ["https://exemple-juridique.fr/embauche-guide", 120, true, 0.55],
].map(([url, clics, verif, score], i) => ({
  alerte_id: `${"a".repeat(31)}${i}`,
  site_id: "s1",
  changement_id: "c1",
  article_id: "LEGIARTI000006901112",
  page_url: url as string,
  clics_90j: clics as number,
  priorite: i + 1,
  statut: i === 1 ? "TRAITEE" : "A_TRAITER",
  a_verifier: verif as boolean,
  score_rattachement: score as number,
  date_effet: "2027-01-01",
  cree_le: new Date().toISOString(),
  valeurs_perimees: i === 0 ? ["2 mois"] : [],
  changement: CHANGEMENT,
}));

export const VERSIONS_DEMO = new Map([
  ["LEGIARTI000006901112", { texte: "La période d'essai du salarié en contrat de travail à durée indéterminée a une durée maximale de deux mois pour les ouvriers et les employés.", date_debut: "2008-06-27", etat: "MODIFIE" }],
  ["LEGIARTI000099999999", { texte: "La période d'essai du salarié en contrat de travail à durée indéterminée a une durée maximale de trois mois pour les ouvriers et les employés.\nElle peut être renouvelée une fois.", date_debut: "2027-01-01", etat: "VIGUEUR_DIFF" }],
]);

export const DEMO_NOTION = {
  notion: { notion_id: "N0123456789abcde", libelle: "période d'essai", situation_de_vie: "être embauché en CDI" },
  extractions: [
    { notion_id: "N0123456789abcde", article_version_id: "LEGIARTI000006901112", score_confiance: 0.95, modele_llm: "modele-demo", version_prompt: "v1", extrait_le: "2026-11-20T10:00:00Z", statut_validation: "AUTO" },
  ],
  versions: [
    { version_id: "LEGIARTI000006901112", article_id: "ART1", num: "L1221-19", etat: "VIGUEUR", date_debut: "2008-06-27", date_fin: null, texte: "La période d'essai du salarié en contrat de travail à durée indéterminée a une durée maximale de deux mois pour les ouvriers et les employés." },
  ],
  historique: [
    { version_id: "LEGIARTI000099999999", article_id: "ART1", num: "L1221-19", etat: "VIGUEUR_DIFF", date_debut: "2027-01-01", date_fin: null, texte: null },
    { version_id: "LEGIARTI000006901112", article_id: "ART1", num: "L1221-19", etat: "VIGUEUR", date_debut: "2008-06-27", date_fin: "2027-01-01", texte: null },
  ],
  liens: [
    { page_url: "https://exemple-juridique.fr/periode-essai-cdi", article_id: "ART1", notion_id: null, methode: "CITATION_EXPLICITE", score_rattachement: 1, detecte_le: "2026-11-23T03:10:00Z" },
    { page_url: "https://exemple-juridique.fr/embauche-guide", article_id: "ART1", notion_id: "N0123456789abcde", methode: "LLM", score_rattachement: 0.55, detecte_le: "2026-11-23T03:12:00Z" },
  ],
};
