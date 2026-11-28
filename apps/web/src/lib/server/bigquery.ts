/**
 * Seul point d'accès à BigQuery. Code serveur uniquement : les identifiants
 * (compte de service lecture seule) ne quittent jamais le serveur.
 */
import "server-only";
import { BigQuery } from "@google-cloud/bigquery";
import { envServeur } from "./env";
import { preparerRequeteClient, type SpecRequete } from "./requete-client";
import type { TableClient } from "./tables-client";

let client: BigQuery | null = null;

function bq(): BigQuery {
  client ??= new BigQuery({ projectId: envServeur().GCP_PROJECT, location: "europe-west9" });
  return client;
}

export async function lireClient<T extends TableClient>(
  tenantId: string,
  spec: SpecRequete<T>,
): Promise<Record<string, unknown>[]> {
  const { query, params } = preparerRequeteClient(envServeur().GCP_PROJECT, tenantId, spec);
  const [rows] = await bq().query({ query, params, location: "europe-west9" });
  return rows as Record<string, unknown>[];
}
