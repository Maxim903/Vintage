import "server-only";
import {
  aplatir,
  fusionner,
  type AlerteBrute,
  type AlerteVue,
  type Changement,
  type Statut,
} from "../alertes";
import { lireClient, lireMarts } from "./bigquery";
import { ALERTES_DEMO, modeDemo, VERSIONS_DEMO } from "./demo";
import { supabaseServeur } from "./supabase";

const COLONNES = [
  "alerte_id",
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
  "valeurs_perimees",
] as const;

/** Alertes du tenant courant : données BigQuery (filtrées par tenant) + statuts Supabase (RLS). */
export async function chargerAlertes(
  tenantId: string,
  filtre?: { alerteId?: string },
): Promise<AlerteVue[]> {
  if (modeDemo()) return ALERTES_DEMO.filter((a) => !filtre?.alerteId || a.alerte_id === filtre.alerteId);
  const brutes = (
    await lireClient(tenantId, {
      table: "client_alerte",
      colonnes: COLONNES,
      egal: filtre?.alerteId ? { alerte_id: filtre.alerteId } : undefined,
      trierPar: [{ colonne: "priorite", sens: "ASC" }],
      limite: 2000,
    })
  ).map((r) => aplatir<AlerteBrute>(r));

  const sb = await supabaseServeur();
  const { data: statuts } = await sb
    .from("alertes_statut")
    .select("alerte_id, statut")
    .eq("tenant_id", tenantId);
  const parAlerte = new Map((statuts ?? []).map((s) => [s.alerte_id as string, s.statut as Statut]));

  const changements = (
    await lireMarts(
      "changement_article",
      "changement_id",
      brutes.map((a) => a.changement_id),
    )
  ).map((r) => aplatir<Changement>(r));
  return fusionner(brutes, parAlerte, new Map(changements.map((c) => [c.changement_id, c])));
}

export async function chargerVersions(
  ids: (string | null)[],
): Promise<Map<string, { texte: string; date_debut: string | null; etat: string }>> {
  if (modeDemo()) return VERSIONS_DEMO;
  const rows = await lireMarts(
    "dim_article_version",
    "version_id",
    ids.filter((x): x is string => !!x),
  );
  return new Map(
    rows.map((r) => {
      const v = aplatir<{ version_id: string; texte: string; date_debut: string | null; etat: string }>(r);
      return [v.version_id, v];
    }),
  );
}
