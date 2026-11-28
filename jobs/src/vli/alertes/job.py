"""Job quotidien des alertes : changements -> alertes par tenant -> e-mails -> contrôle 48 h.

Lancé après le job corpus. Un changement n'est « traité » (``ops.changement_traite``)
qu'une fois les alertes de tous les tenants écrites ; un changement publié depuis plus de
48 h sans traitement déclenche l'événement ``retard_detection_48h`` (alerte d'exploitation).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from vli.alertes.email import envoyer_recapitulatif
from vli.alertes.generation import BilanAlertes, generer_alertes
from vli.journal import journaliser
from vli.ops import DETECTION_SLA, utcnow
from vli.providers.base import EmailProvider
from vli.warehouse import Row, Warehouse


@dataclass(frozen=True)
class Destinataires:
    tenant_id: str
    emails: tuple[str, ...]


@dataclass
class BilanJour:
    changements: int = 0
    alertes: list[BilanAlertes] = field(default_factory=list)
    emails: int = 0
    retards: list[str] = field(default_factory=list)


def changements_a_traiter(wh: Warehouse) -> list[Row]:
    traites = {r["changement_id"] for r in wh.select("ops.changement_traite")}
    return [c for c in wh.select("marts.changement_article") if c["changement_id"] not in traites]


def _date(v: object) -> date | None:
    if v is None or isinstance(v, date):
        return v
    return date.fromisoformat(str(v))


def retards(wh: Warehouse, maintenant: datetime) -> list[str]:
    """Changements publiés depuis plus de 48 h et toujours non traités."""
    limite = (maintenant - DETECTION_SLA).date()
    out = []
    for c in changements_a_traiter(wh):
        publie = _date(c.get("date_publication"))
        if publie is not None and publie < limite:
            out.append(c["changement_id"])
    return out


def alertes_du_jour(
    wh: Warehouse,
    tenants: Sequence[Destinataires],
    email: EmailProvider,
    url_app: str,
    *,
    dry_run: bool = False,
    maintenant: datetime | None = None,
) -> BilanJour:
    now = maintenant or utcnow()
    bilan = BilanJour()
    changements = changements_a_traiter(wh)
    bilan.changements = len(changements)
    par_id = {c["changement_id"]: c for c in wh.select("marts.changement_article")}
    nums = {a["article_id"]: a.get("num") for a in wh.select("marts.dim_article")}
    for c in par_id.values():
        c.setdefault("num", nums.get(c["article_id"]))

    # Le retard se mesure AVANT de marquer les changements comme traités : un changement
    # traité pour la première fois après 48 h doit quand même déclencher l'alerte d'exploitation.
    bilan.retards = retards(wh, now)
    if not dry_run:
        for t in tenants:
            bilan.alertes.append(generer_alertes(wh, t.tenant_id, changements, maintenant=now))
        if changements:
            wh.upsert(
                "ops.changement_traite",
                [
                    {
                        "changement_id": c["changement_id"],
                        "date_publication": c.get("date_publication"),
                        "nb_alertes": sum(
                            1
                            for b in bilan.alertes
                            for a in b.nouvelles
                            if a["changement_id"] == c["changement_id"]
                        ),
                        "traite_le": now.isoformat(),
                    }
                    for c in changements
                ],
                key=("changement_id",),
            )
        for t in tenants:
            bilan.emails += envoyer_recapitulatif(
                wh, email, t.tenant_id, t.emails, par_id, url_app, dry_run=dry_run
            )

    for cid in bilan.retards:
        journaliser("retard_detection_48h", "ERROR", changement_id=cid)
    journaliser(
        "alertes_du_jour",
        changements=bilan.changements,
        nouvelles=sum(len(b.nouvelles) for b in bilan.alertes),
        emails=bilan.emails,
        retards=len(bilan.retards),
        dry_run=dry_run,
    )
    return bilan
