"""Suppression complète des données d'un client à la résiliation (§16).

Déroulé, pour chaque tenant résilié depuis plus que le délai de grâce :
1. connexions Search Console : jeton révoqué chez Google et secret supprimé ;
2. BigQuery : toutes les lignes du tenant dans le dataset ``client`` ;
3. stockage : pages HTML archivées du tenant (bucket « clients », sans verrou de rétention) ;
4. Supabase : suppression du tenant (cascade : membres, sites, statuts, quotas,
   abonnements, connexions…).
L'étape Supabase vient en dernier : si une étape échoue, le tenant reste « résilié » et la
purge est reprise au passage suivant (chaque étape est idempotente).
Les données de facturation détenues par Stripe (factures) relèvent des obligations
comptables et ne sont pas supprimées ici.
Le corpus juridique (raw, staging, marts) ne contient aucune donnée client.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from vli.journal import journaliser
from vli.ops import utcnow
from vli.storage import StockageBrut

DELAI_DE_GRACE = timedelta(days=30)
TABLES_CLIENT = [
    "client.client_alerte",
    "client.client_page_notion",
    "client.client_trafic_page",
    "client.client_page",
]


@dataclass(frozen=True)
class TenantResilie:
    id: str
    resilie_le: datetime


class DepotRgpd(Protocol):
    def tenants_resilies(self) -> list[TenantResilie]: ...

    def connexions_du_tenant(self, tenant_id: str) -> list[dict[str, str]]: ...

    def supprimer_tenant(self, tenant_id: str) -> None: ...


@dataclass
class BilanPurge:
    tenants: list[str] = field(default_factory=list)
    lignes_bigquery: int = 0
    objets_stockage: int = 0
    jetons_revoques: int = 0


def purger(
    depot: DepotRgpd,
    supprimer_bigquery: Callable[[str, list[str]], int],
    stockage_clients: StockageBrut,
    revoquer_jeton: Callable[[dict[str, str]], None],
    *,
    maintenant: datetime | None = None,
    delai: timedelta = DELAI_DE_GRACE,
    dry_run: bool = False,
) -> BilanPurge:
    now = maintenant or utcnow()
    bilan = BilanPurge()
    a_purger: Iterable[TenantResilie] = [
        t for t in depot.tenants_resilies() if now - t.resilie_le >= delai
    ]
    for t in a_purger:
        bilan.tenants.append(t.id)
        if dry_run:
            continue
        for c in depot.connexions_du_tenant(t.id):
            revoquer_jeton(c)
            bilan.jetons_revoques += 1
        bilan.lignes_bigquery += supprimer_bigquery(t.id, TABLES_CLIENT)
        bilan.objets_stockage += stockage_clients.supprimer_prefixe(f"clients/{t.id}/")
        depot.supprimer_tenant(t.id)
        journaliser("tenant_purge", tenant_id=t.id, resilie_le=t.resilie_le.isoformat())
    return bilan
