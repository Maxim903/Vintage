"""Maîtrise des coûts des appels payants.

``PaidCallGuard`` est le passage obligé de tout appel payant :
1. cache / idempotence : une requête identique n'est jamais payée deux fois ;
2. mode dry-run : on estime le coût sans appeler le fournisseur ;
3. budget plafonné par lot et par tenant (mois en cours) ;
4. journal des coûts dans ``ops.fait_cout_api``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from vli.ops import utcnow
from vli.providers.base import CallResult, PaidProvider, PaidRequest
from vli.warehouse import Warehouse

COUTS = "ops.fait_cout_api"
CACHE = "ops.cache_appel"


class BudgetDepasse(RuntimeError):
    """L'appel ferait dépasser un plafond de budget."""


@dataclass
class Budget:
    plafond_lot_eur: float
    plafond_tenant_mois_eur: float | None = None
    depense_lot_eur: float = 0.0

    def depense_tenant_mois(self, wh: Warehouse, tenant_id: str, now: datetime) -> float:
        mois = now.strftime("%Y-%m")
        return sum(
            float(r["cout_eur"])
            for r in wh.select(COUTS, {"tenant_id": tenant_id, "dry_run": False})
            if str(r["cree_le"]).startswith(mois)
        )

    def reserver(self, wh: Warehouse, tenant_id: str | None, cout: float, now: datetime) -> None:
        if self.depense_lot_eur + cout > self.plafond_lot_eur:
            raise BudgetDepasse(
                f"Plafond du lot atteint ({self.depense_lot_eur:.4f} + {cout:.4f} "
                f"> {self.plafond_lot_eur:.2f} €)"
            )
        if tenant_id and self.plafond_tenant_mois_eur is not None:
            deja = self.depense_tenant_mois(wh, tenant_id, now)
            if deja + cout > self.plafond_tenant_mois_eur:
                raise BudgetDepasse(f"Plafond mensuel du tenant {tenant_id} atteint")
        self.depense_lot_eur += cout


@dataclass
class DryRunReport:
    nb_appels: int = 0
    nb_en_cache: int = 0
    cout_estime_eur: float = 0.0
    par_operation: dict[str, float] = field(default_factory=dict)

    def resume(self) -> str:
        lignes = [
            f"Appels à effectuer : {self.nb_appels} (déjà en cache : {self.nb_en_cache})",
            f"Coût estimé : {self.cout_estime_eur:.4f} €",
        ]
        lignes += [f"  - {op} : {c:.4f} €" for op, c in sorted(self.par_operation.items())]
        return "\n".join(lignes)


@dataclass
class PaidCallGuard:
    wh: Warehouse
    budget: Budget
    lot_id: str
    dry_run: bool = False
    rapport: DryRunReport = field(default_factory=DryRunReport)

    def _cache_get(self, key: str) -> CallResult | None:
        rows = self.wh.select(CACHE, {"cle": key})
        if not rows:
            return None
        r = rows[-1]
        return CallResult(data=json.loads(r["reponse_json"]), cout_eur=0.0, modele=r.get("modele"))

    def call(
        self,
        provider: PaidProvider,
        req: PaidRequest,
        valider: Callable[[CallResult], bool] | None = None,
    ) -> CallResult | None:
        """Renvoie le résultat (éventuellement depuis le cache), ou ``None`` en dry-run.

        ``valider`` décide si la réponse peut être mise en cache (par défaut : oui).
        """
        key = req.key()
        cached = self._cache_get(key)
        if cached is not None:
            self.rapport.nb_en_cache += 1
            return cached

        now = utcnow()
        estimation = provider.estimate(req)
        if self.dry_run:
            self.rapport.nb_appels += 1
            self.rapport.cout_estime_eur += estimation.cout_eur
            op = f"{provider.name}/{req.operation}"
            self.rapport.par_operation[op] = (
                self.rapport.par_operation.get(op, 0.0) + estimation.cout_eur
            )
            return None

        self.budget.reserver(self.wh, req.tenant_id, estimation.cout_eur, now)
        result = provider.execute(req)
        # Le plafond du lot suit la dépense réelle, pas seulement l'estimation.
        self.budget.depense_lot_eur += result.cout_eur - estimation.cout_eur
        # Le coût est journalisé AVANT la mise en cache : si la journalisation échoue,
        # rien n'est en cache et la reprise refera (et journalisera) l'appel. L'inverse
        # ferait disparaître une dépense du journal et du contrôle budgétaire.
        self.wh.insert_rows(
            COUTS,
            [
                {
                    "cle": key,
                    "lot_id": self.lot_id,
                    "tenant_id": req.tenant_id,
                    "fournisseur": provider.name,
                    "operation": req.operation,
                    "modele": result.modele,
                    "unites_json": json.dumps(result.unites),
                    "cout_eur": result.cout_eur,
                    "dry_run": False,
                    "cree_le": now.isoformat(),
                }
            ],
        )
        if valider is None or valider(result):
            # Une réponse rejetée (ex. JSON hors schéma) n'est pas mise en cache :
            # une reprise ultérieure interrogera de nouveau le fournisseur.
            self.wh.upsert(
                CACHE,
                [
                    {
                        "cle": key,
                        "fournisseur": provider.name,
                        "operation": req.operation,
                        "modele": result.modele,
                        "reponse_json": json.dumps(result.data, ensure_ascii=False),
                        "cree_le": now.isoformat(),
                    }
                ],
                key=("cle",),
            )
        return result
