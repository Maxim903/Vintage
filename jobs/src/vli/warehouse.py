"""Accès à l'entrepôt analytique.

Deux implémentations partagent la même interface :
- ``InMemoryWarehouse`` pour les tests et le développement local ;
- ``BigQueryWarehouse`` pour les environnements GCP.

Règle d'isolation : toute lecture ou écriture dans le dataset ``client`` passe par
``TenantScope``, qui impose et injecte le ``tenant_id``. Un appel direct sans tenant
sur ce dataset lève ``TenantIsolationError``.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

Row = dict[str, Any]

CLIENT_DATASET = "client"
_TABLE_RE = re.compile(r"^(raw|staging|marts|client|ops)\.[a-z_][a-z0-9_]*$")


class TenantIsolationError(RuntimeError):
    """Accès au dataset client sans filtre tenant_id."""


def _check_table(table: str) -> str:
    if not _TABLE_RE.match(table):
        raise ValueError(f"Nom de table invalide : {table!r} (attendu dataset.table)")
    return table.split(".", 1)[0]


class Warehouse(Protocol):
    def insert_rows(self, table: str, rows: Iterable[Row], *, tenant_id: str | None = None) -> int:
        """Insère des lignes ; renvoie le nombre de lignes écrites."""
        ...

    def select(
        self, table: str, where: Mapping[str, Any] | None = None, *, tenant_id: str | None = None
    ) -> list[Row]:
        """Lit les lignes dont les colonnes égalent ``where``."""
        ...

    def upsert(
        self, table: str, rows: Iterable[Row], key: tuple[str, ...], *, tenant_id: str | None = None
    ) -> int:
        """Insère ou remplace selon la clé ``key`` (idempotent)."""
        ...


def _enforce_tenant(table: str, rows_or_where: Any, tenant_id: str | None) -> None:
    dataset = _check_table(table)
    if dataset != CLIENT_DATASET:
        return
    if not tenant_id:
        raise TenantIsolationError(f"Accès à {table} sans tenant_id")
    if isinstance(rows_or_where, Mapping) and rows_or_where.get("tenant_id") not in (
        None,
        tenant_id,
    ):
        raise TenantIsolationError("Filtre sur un autre tenant refusé")


@dataclass
class InMemoryWarehouse:
    """Entrepôt en mémoire, fidèle aux règles d'isolation de l'entrepôt réel."""

    tables: dict[str, list[Row]] = field(default_factory=dict)

    def insert_rows(self, table: str, rows: Iterable[Row], *, tenant_id: str | None = None) -> int:
        _enforce_tenant(table, rows, tenant_id)
        data = self.tables.setdefault(table, [])
        n = 0
        for row in rows:
            row = dict(row)
            if tenant_id is not None:
                if row.get("tenant_id") not in (None, tenant_id):
                    raise TenantIsolationError("Ligne d'un autre tenant refusée")
                row["tenant_id"] = tenant_id
            data.append(row)
            n += 1
        return n

    def select(
        self, table: str, where: Mapping[str, Any] | None = None, *, tenant_id: str | None = None
    ) -> list[Row]:
        _enforce_tenant(table, where, tenant_id)
        cond = dict(where or {})
        if tenant_id is not None:
            cond["tenant_id"] = tenant_id
        return [
            copy.deepcopy(r)
            for r in self.tables.get(table, [])
            if all(r.get(k) == v for k, v in cond.items())
        ]

    def upsert(
        self, table: str, rows: Iterable[Row], key: tuple[str, ...], *, tenant_id: str | None = None
    ) -> int:
        _enforce_tenant(table, rows, tenant_id)
        nouvelles: dict[tuple[Any, ...], Row] = {}
        for row in rows:
            row = dict(row)
            if tenant_id is not None:
                if row.get("tenant_id") not in (None, tenant_id):
                    raise TenantIsolationError("Ligne d'un autre tenant refusée")
                row["tenant_id"] = tenant_id
            nouvelles[tuple(row.get(c) for c in key)] = row  # dernière valeur gagnante
        data = self.tables.setdefault(table, [])
        data[:] = [r for r in data if tuple(r.get(c) for c in key) not in nouvelles]
        data.extend(nouvelles.values())
        return len(nouvelles)

    def delete_tenant(self, tenant_id: str) -> int:
        """Suppression RGPD : efface toutes les lignes d'un tenant du dataset client."""
        n = 0
        for table, rows in self.tables.items():
            if table.split(".", 1)[0] != CLIENT_DATASET:
                continue
            keep = [r for r in rows if r.get("tenant_id") != tenant_id]
            n += len(rows) - len(keep)
            self.tables[table] = keep
        return n


@dataclass(frozen=True)
class TenantScope:
    """Vue d'un entrepôt restreinte à un tenant : seul moyen de lire le dataset client."""

    warehouse: Warehouse
    tenant_id: str

    def __post_init__(self) -> None:
        if not self.tenant_id:
            raise TenantIsolationError("tenant_id vide")

    def insert_rows(self, table: str, rows: Iterable[Row]) -> int:
        return self.warehouse.insert_rows(table, rows, tenant_id=self.tenant_id)

    def select(self, table: str, where: Mapping[str, Any] | None = None) -> list[Row]:
        return self.warehouse.select(table, where, tenant_id=self.tenant_id)

    def upsert(self, table: str, rows: Iterable[Row], key: tuple[str, ...]) -> int:
        return self.warehouse.upsert(table, rows, key, tenant_id=self.tenant_id)
