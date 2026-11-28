"""Implémentation BigQuery de l'interface ``Warehouse``.

- Écritures par jobs de chargement (gratuits, pas de buffer de streaming qui bloque le DML).
- ``upsert`` : chargement dans une table temporaire puis ``MERGE`` sur la clé.
- Lectures par requêtes paramétrées ; les noms de colonnes sont validés.
- Dataset ``client`` : filtre ``tenant_id`` obligatoire (voir ``_enforce_tenant``).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Mapping
from typing import Any

from vli.warehouse import Row, TenantIsolationError, _check_table, _enforce_tenant

_COL_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


def _col(name: str) -> str:
    if not _COL_RE.match(name):
        raise ValueError(f"Nom de colonne invalide : {name!r}")
    return name


class BigQueryWarehouse:
    def __init__(self, project: str, dataset_prefix: str = "", location: str = "europe-west9"):
        from google.cloud import bigquery  # import paresseux : dépendance optionnelle « gcp »

        self._bq = bigquery
        self.client = bigquery.Client(project=project, location=location)
        self.project = project
        self.prefix = dataset_prefix
        self.location = location

    def _fq(self, table: str) -> str:
        _check_table(table)
        dataset, name = table.split(".", 1)
        return f"{self.project}.{self.prefix}{dataset}.{name}"

    def _prepare(self, rows: Iterable[Row], tenant_id: str | None) -> list[Row]:
        out = []
        for row in rows:
            row = dict(row)
            if tenant_id is not None:
                if row.get("tenant_id") not in (None, tenant_id):
                    raise TenantIsolationError("Ligne d'un autre tenant refusée")
                row["tenant_id"] = tenant_id
            out.append(row)
        return out

    def insert_rows(self, table: str, rows: Iterable[Row], *, tenant_id: str | None = None) -> int:
        _enforce_tenant(table, rows, tenant_id)
        data = self._prepare(rows, tenant_id)
        if not data:
            return 0
        cfg = self._bq.LoadJobConfig(write_disposition="WRITE_APPEND")
        self.client.load_table_from_json(data, self._fq(table), job_config=cfg).result()
        return len(data)

    def select(
        self, table: str, where: Mapping[str, Any] | None = None, *, tenant_id: str | None = None
    ) -> list[Row]:
        _enforce_tenant(table, where, tenant_id)
        cond = dict(where or {})
        if tenant_id is not None:
            cond["tenant_id"] = tenant_id
        clauses, params = [], []
        for i, (k, v) in enumerate(cond.items()):
            clauses.append(f"{_col(k)} = @p{i}")
            params.append(self._bq.ScalarQueryParameter(f"p{i}", _bq_type(v), v))
        sql = f"SELECT * FROM `{self._fq(table)}`"  # noqa: S608 (nom de table validé)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        cfg = self._bq.QueryJobConfig(query_parameters=params)
        return [dict(r) for r in self.client.query(sql, job_config=cfg).result()]

    def upsert(
        self, table: str, rows: Iterable[Row], key: tuple[str, ...], *, tenant_id: str | None = None
    ) -> int:
        _enforce_tenant(table, rows, tenant_id)
        data = self._prepare(rows, tenant_id)
        if not data:
            return 0
        target = self._fq(table)
        dataset = target.rsplit(".", 1)[0]
        tmp = f"{dataset}._tmp_{uuid.uuid4().hex}"
        schema = self.client.get_table(target).schema
        cfg = self._bq.LoadJobConfig(schema=schema, write_disposition="WRITE_TRUNCATE")
        self.client.load_table_from_json(data, tmp, job_config=cfg).result()
        try:
            cols = [f.name for f in schema]
            # IS NOT DISTINCT FROM : une clé contenant NULL reste une même clé (pas de doublon).
            on = " AND ".join(f"T.{_col(k)} IS NOT DISTINCT FROM S.{_col(k)}" for k in key)
            if tenant_id is not None:
                on += " AND T.tenant_id = S.tenant_id"
            sets = ", ".join(f"{_col(c)} = S.{_col(c)}" for c in cols)
            names = ", ".join(cols)
            values = ", ".join(f"S.{c}" for c in cols)
            sql = (
                f"MERGE `{target}` T USING `{tmp}` S ON {on} "  # noqa: S608
                f"WHEN MATCHED THEN UPDATE SET {sets} "
                f"WHEN NOT MATCHED THEN INSERT ({names}) VALUES ({values})"
            )
            self.client.query(sql).result()
        finally:
            self.client.delete_table(tmp, not_found_ok=True)
        return len(data)


def _bq_type(v: Any) -> str:
    if isinstance(v, bool):
        return "BOOL"
    if isinstance(v, int):
        return "INT64"
    if isinstance(v, float):
        return "FLOAT64"
    return "STRING"


def supprimer_tenant_bigquery(wh: BigQueryWarehouse, tenant_id: str, tables: list[str]) -> int:
    """Suppression RGPD dans le dataset client (DELETE paramétré, table par table)."""
    n = 0
    for table in tables:
        if not table.startswith("client."):
            raise ValueError("Seul le dataset client contient des données de tenant")
        cfg = wh._bq.QueryJobConfig(
            query_parameters=[wh._bq.ScalarQueryParameter("t", "STRING", tenant_id)]
        )
        job = wh.client.query(
            f"DELETE FROM `{wh._fq(table)}` WHERE tenant_id = @t",  # noqa: S608 (nom validé)
            job_config=cfg,
        )
        job.result()
        n += int(job.num_dml_affected_rows or 0)
    return n
