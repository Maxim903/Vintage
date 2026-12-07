/** Logique d'affichage des alertes (pure, testée) : fusion BigQuery + statuts Supabase. */

export type Statut = "A_TRAITER" | "TRAITEE" | "NON_PERTINENTE";
export const STATUTS: Statut[] = ["A_TRAITER", "TRAITEE", "NON_PERTINENTE"];
export const LIBELLES_STATUT: Record<Statut, string> = {
  A_TRAITER: "À traiter",
  TRAITEE: "Traitée",
  NON_PERTINENTE: "Non pertinente",
};
export const LIBELLES_TYPE: Record<string, string> = {
  MODIFICATION: "Modifié",
  ABROGATION: "Abrogé",
  CREATION: "Créé",
};

export interface AlerteBrute {
  alerte_id: string;
  site_id: string;
  changement_id: string;
  article_id: string;
  page_url: string;
  clics_90j: number | null;
  priorite: number | null;
  statut: string;
  a_verifier: boolean;
  score_rattachement: number | null;
  date_effet: string | null;
  cree_le: string;
  valeurs_perimees?: string[] | null;
}

export interface Changement {
  changement_id: string;
  num: string | null;
  type: string;
  version_avant_id: string | null;
  version_apres_id: string | null;
  date_publication: string | null;
  date_effet: string | null;
  diff_resume: string | null;
}

export interface AlerteVue extends AlerteBrute {
  statut: Statut;
  changement: Changement | null;
}

/** Le statut choisi par l'utilisateur (Supabase) prime sur la copie analytique (BigQuery). */
export function fusionner(
  alertes: AlerteBrute[],
  statuts: Map<string, Statut>,
  changements: Map<string, Changement>,
): AlerteVue[] {
  return alertes
    .map((a) => ({
      ...a,
      statut: statuts.get(a.alerte_id) ?? (STATUTS.includes(a.statut as Statut) ? (a.statut as Statut) : "A_TRAITER"),
      changement: changements.get(a.changement_id) ?? null,
    }))
    .sort(
      (x, y) =>
        (y.clics_90j ?? -1) - (x.clics_90j ?? -1) ||
        (x.priorite ?? Number.MAX_SAFE_INTEGER) - (y.priorite ?? Number.MAX_SAFE_INTEGER) ||
        x.page_url.localeCompare(y.page_url),
    );
}

export function filtrer(alertes: AlerteVue[], statut: Statut | "TOUTES"): AlerteVue[] {
  return statut === "TOUTES" ? alertes : alertes.filter((a) => a.statut === statut);
}

export function dateFr(iso: string | null | undefined): string {
  if (!iso) return "—";
  const [a, m, j] = iso.slice(0, 10).split("-");
  return a && m && j ? `${j}/${m}/${a}` : iso;
}

export function estFuture(iso: string | null | undefined, aujourdhui = new Date()): boolean {
  return !!iso && iso.slice(0, 10) > aujourdhui.toISOString().slice(0, 10);
}

/** BigQuery renvoie les DATE/TIMESTAMP sous forme d'objets { value } : on les aplatit. */
export function aplatir<T>(ligne: Record<string, unknown>): T {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(ligne)) {
    out[k] =
      v && typeof v === "object" && "value" in (v as Record<string, unknown>)
        ? (v as { value: unknown }).value
        : v;
  }
  return out as T;
}

/** Nombre à 2 décimales au format français (0,95). */
export function nombreFr(n: number): string {
  return n.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** Découpe une liste en lots de taille bornée (requêtes `in (…)` de longueur maîtrisée). */
export function lots<T>(items: readonly T[], taille: number): T[][] {
  if (taille < 1) throw new Error("Taille de lot invalide");
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += taille) out.push(items.slice(i, i + taille));
  return out;
}
