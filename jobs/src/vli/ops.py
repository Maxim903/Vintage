"""Journal du pipeline (``ops.pipeline_runs``) et reprise idempotente des lots.

Un lot est identifié par ``(job, lot_id)``. Un lot déjà réussi n'est jamais rejoué ;
un lot en échec est repris. Chaque exécution écrit une ligne de début et une ligne
de fin (statut, nombre de lignes, erreur).
"""

from __future__ import annotations

import traceback
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from vli.warehouse import Warehouse

PIPELINE_RUNS = "ops.pipeline_runs"
DETECTION_SLA = timedelta(hours=48)


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class RunContext:
    run_id: str
    job: str
    lot_id: str
    dry_run: bool
    nb_lignes: int = 0
    details: dict[str, object] = field(default_factory=dict)


class LotDejaTraite(Exception):
    """Le lot a déjà été traité avec succès : rien à faire."""


def lot_deja_reussi(wh: Warehouse, job: str, lot_id: str) -> bool:
    return any(
        r["statut"] == "SUCCES" and not r.get("dry_run")
        for r in wh.select(PIPELINE_RUNS, {"job": job, "lot_id": lot_id})
    )


@contextmanager
def pipeline_run(
    wh: Warehouse, job: str, lot_id: str, *, dry_run: bool = False
) -> Iterator[RunContext]:
    """Encadre l'exécution d'un lot. Lève ``LotDejaTraite`` si le lot a déjà réussi."""
    if lot_deja_reussi(wh, job, lot_id):
        raise LotDejaTraite(f"{job}/{lot_id}")
    ctx = RunContext(run_id=uuid.uuid4().hex, job=job, lot_id=lot_id, dry_run=dry_run)
    debut = utcnow()
    try:
        yield ctx
    except Exception as exc:
        from vli.journal import journaliser

        journaliser("lot_echec", "ERROR", job=job, lot_id=lot_id, erreur=repr(exc)[:500])
        wh.insert_rows(
            PIPELINE_RUNS,
            [_ligne(ctx, debut, "ECHEC", erreur="".join(traceback.format_exception(exc))[-4000:])],
        )
        raise
    wh.insert_rows(PIPELINE_RUNS, [_ligne(ctx, debut, "SUCCES")])


def _ligne(
    ctx: RunContext, debut: datetime, statut: str, erreur: str | None = None
) -> dict[str, object]:
    return {
        "run_id": ctx.run_id,
        "job": ctx.job,
        "lot_id": ctx.lot_id,
        "statut": statut,
        "debut": debut.isoformat(),
        "fin": utcnow().isoformat(),
        "nb_lignes": ctx.nb_lignes,
        "dry_run": ctx.dry_run,
        "erreur": erreur,
    }


def retards_de_detection(
    changements: list[dict[str, object]], maintenant: datetime | None = None
) -> list[dict[str, object]]:
    """Changements publiés depuis plus de 48 h sans alerte émise (``alerte_emise_le`` vide)."""
    now = maintenant or utcnow()
    out = []
    for c in changements:
        publie = c.get("publie_le")
        if not isinstance(publie, datetime) or c.get("alerte_emise_le"):
            continue
        if now - publie > DETECTION_SLA:
            out.append(c)
    return out
