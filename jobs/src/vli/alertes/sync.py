"""Recopie des statuts d'alerte (propriété de Supabase) dans ``client.client_alerte``.

Sens unique Supabase -> BigQuery : l'application n'écrit jamais dans BigQuery, et la copie
sert uniquement à l'analyse (précision des alertes, retours « non pertinente »).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from vli.warehouse import TenantScope, Warehouse

STATUTS = {"A_TRAITER", "TRAITEE", "NON_PERTINENTE"}


def synchroniser_statuts(wh: Warehouse, statuts: Iterable[Mapping[str, object]]) -> int:
    par_tenant: dict[str, dict[str, str]] = {}
    for s in statuts:
        if s.get("statut") in STATUTS:
            par_tenant.setdefault(str(s["tenant_id"]), {})[str(s["alerte_id"])] = str(s["statut"])
    n = 0
    for tenant_id, nouveaux in par_tenant.items():
        scope = TenantScope(wh, tenant_id)
        maj = [
            {**a, "statut": nouveaux[a["alerte_id"]]}
            for a in scope.select("client.client_alerte")
            if a["alerte_id"] in nouveaux and a["statut"] != nouveaux[a["alerte_id"]]
        ]
        if maj:
            n += scope.upsert("client.client_alerte", maj, key=("tenant_id", "alerte_id"))
    return n
