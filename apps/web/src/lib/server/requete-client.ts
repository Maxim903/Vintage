/**
 * Construction des requêtes BigQuery sur le dataset `client`.
 *
 * Garanties :
 * - le filtre `tenant_id = @tenant_id` est toujours ajouté et ne peut pas être remplacé ;
 * - tables et colonnes viennent d'une liste blanche ; les valeurs passent en paramètres ;
 * - aucune requête sans tenant_id n'est possible.
 * Ce module est pur (aucun accès réseau) pour être testé facilement.
 */
import { TABLES_CLIENT, type ColonneDe, type TableClient } from "./tables-client";

export class ErreurIsolationTenant extends Error {}

export type Valeur = string | number | boolean;

export interface SpecRequete<T extends TableClient> {
  table: T;
  colonnes: readonly ColonneDe<T>[];
  egal?: Partial<Record<ColonneDe<T>, Valeur>>;
  dans?: Partial<Record<ColonneDe<T>, readonly Valeur[]>>;
  trierPar?: { colonne: ColonneDe<T>; sens: "ASC" | "DESC" }[];
  limite?: number;
}

export interface RequetePreparee {
  query: string;
  params: Record<string, Valeur | readonly Valeur[]>;
}

const TENANT_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function verifierColonne(table: TableClient, colonne: string): void {
  if (!(TABLES_CLIENT[table] as readonly string[]).includes(colonne)) {
    throw new Error(`Colonne non autorisée : ${table}.${colonne}`);
  }
}

export function preparerRequeteClient<T extends TableClient>(
  projet: string,
  tenantId: string,
  spec: SpecRequete<T>,
): RequetePreparee {
  if (!TENANT_RE.test(tenantId)) {
    throw new ErreurIsolationTenant("tenant_id absent ou invalide");
  }
  if (!(spec.table in TABLES_CLIENT)) {
    throw new Error(`Table non autorisée : ${String(spec.table)}`);
  }
  if (!/^[a-z][a-z0-9-]{4,28}[a-z0-9]$/.test(projet)) {
    throw new Error("Identifiant de projet invalide");
  }
  if (spec.colonnes.length === 0) throw new Error("Aucune colonne demandée");
  spec.colonnes.forEach((c) => verifierColonne(spec.table, c));

  const params: RequetePreparee["params"] = { tenant_id: tenantId };
  const conditions = ["tenant_id = @tenant_id"];
  let i = 0;

  for (const [col, val] of Object.entries(spec.egal ?? {})) {
    if (col === "tenant_id") {
      if (val !== tenantId) throw new ErreurIsolationTenant("Filtre sur un autre tenant refusé");
      continue;
    }
    verifierColonne(spec.table, col);
    const p = `p${i++}`;
    conditions.push(`${col} = @${p}`);
    params[p] = val as Valeur;
  }
  for (const [col, vals] of Object.entries(spec.dans ?? {})) {
    if (col === "tenant_id") throw new ErreurIsolationTenant("Filtre tenant_id multiple refusé");
    verifierColonne(spec.table, col);
    const p = `p${i++}`;
    conditions.push(`${col} IN UNNEST(@${p})`);
    params[p] = vals as readonly Valeur[];
  }

  let query =
    `SELECT ${spec.colonnes.join(", ")} FROM \`${projet}.client.${spec.table}\`` +
    ` WHERE ${conditions.join(" AND ")}`;
  if (spec.trierPar?.length) {
    spec.trierPar.forEach((t) => verifierColonne(spec.table, t.colonne));
    query += ` ORDER BY ${spec.trierPar
      .map((t) => `${t.colonne} ${t.sens === "DESC" ? "DESC" : "ASC"}`)
      .join(", ")}`;
  }
  const limite = Math.min(Math.max(Math.trunc(spec.limite ?? 500), 1), 5000);
  query += ` LIMIT ${limite}`;
  return { query, params };
}
