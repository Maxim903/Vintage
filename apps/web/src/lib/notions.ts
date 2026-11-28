/** Fiche notion : assemblage des données (logique pure, testée). */

export const ID_NOTION = /^N[0-9a-f]{15}$/;

export interface VersionArticle {
  version_id: string;
  article_id: string;
  num: string | null;
  etat: string;
  date_debut: string | null;
  date_fin: string | null;
  texte: string | null;
}
export interface Extraction {
  notion_id: string;
  article_version_id: string;
  score_confiance: number;
  modele_llm: string;
  version_prompt: string;
  extrait_le: string;
  statut_validation: string;
}
export interface LienPage {
  page_url: string;
  article_id: string | null;
  notion_id: string | null;
  methode: string;
  score_rattachement: number;
  detecte_le: string;
}

export interface ArticleFiche {
  article_id: string;
  num: string | null;
  enVigueur: VersionArticle | null;
  versions: VersionArticle[];
  extraction: Extraction | null;
}

export const LIBELLES_ETAT: Record<string, string> = {
  VIGUEUR: "En vigueur",
  VIGUEUR_DIFF: "Entrée en vigueur à venir",
  MODIFIE: "Modifié",
  ABROGE: "Abrogé",
  ABROGE_DIFF: "Abrogation à venir",
  TRANSFERE: "Transféré",
};

/** Articles de la notion, versions triées de la plus récente à la plus ancienne. */
export function articlesDeLaNotion(
  extractions: Extraction[],
  versionsExtraites: VersionArticle[],
  historique: VersionArticle[],
): ArticleFiche[] {
  const parVersion = new Map(versionsExtraites.map((v) => [v.version_id, v]));
  const articles = new Map<string, ArticleFiche>();
  for (const e of extractions) {
    const v = parVersion.get(e.article_version_id);
    if (!v || articles.has(v.article_id)) continue;
    const versions = historique
      .filter((h) => h.article_id === v.article_id)
      .sort((a, b) => (b.date_debut ?? "").localeCompare(a.date_debut ?? ""));
    articles.set(v.article_id, {
      article_id: v.article_id,
      num: v.num,
      enVigueur: versions.find((x) => x.etat === "VIGUEUR") ?? null,
      versions,
      extraction: e,
    });
  }
  return [...articles.values()].sort((a, b) => (a.num ?? "").localeCompare(b.num ?? ""));
}

/** Pages du client qui traitent la notion (directement, ou via un de ses articles). */
export function pagesDeLaNotion(liens: LienPage[], notionId: string, articles: string[]): LienPage[] {
  const meilleur = new Map<string, LienPage>();
  for (const l of liens) {
    if (l.notion_id !== notionId && !(l.article_id && articles.includes(l.article_id))) continue;
    const avant = meilleur.get(l.page_url);
    if (!avant || l.score_rattachement > avant.score_rattachement) meilleur.set(l.page_url, l);
  }
  return [...meilleur.values()].sort((a, b) => b.score_rattachement - a.score_rattachement);
}
