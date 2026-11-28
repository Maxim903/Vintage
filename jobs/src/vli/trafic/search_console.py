"""Récupération des clics et impressions par page (Search Console) -> ``client.client_trafic_page``.

- Accès en lecture seule, avec le jeton de rafraîchissement chiffré du client.
- Un lot par connexion et par jour (``ops.pipeline_runs``) ; les mois sont réécrits par
  upsert : rejouer ne crée aucun doublon et met à jour le mois en cours.
- Jeton révoqué ou expiré côté Google : la connexion est signalée, les autres continuent
  (mode dégradé : les alertes se classent alors par score de rattachement).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

from vli.journal import journaliser
from vli.ops import LotDejaTraite, pipeline_run, utcnow
from vli.warehouse import TenantScope, Warehouse

TAILLE_PAGE = 25000
MOIS_RECUPERES = 3  # fenêtre de 90 jours utilisée pour prioriser les alertes


class AccesPerdu(RuntimeError):
    """Jeton refusé par Google (révoqué par l'utilisateur, expiré…)."""


@dataclass(frozen=True)
class Connexion:
    id: str
    tenant_id: str
    site_id: str
    propriete: str
    secret_ref: str


class ClientSearchConsole(Protocol):
    def requete(
        self, connexion: Connexion, debut: date, fin: date, debut_ligne: int
    ) -> list[dict[str, object]]:
        """Lignes ``{"keys": [page], "clicks": n, "impressions": n, "position": x}``."""
        ...


def mois_recents(aujourdhui: date, n: int = MOIS_RECUPERES) -> list[tuple[date, date]]:
    """Les ``n`` derniers mois (mois en cours inclus), du plus ancien au plus récent."""
    out = []
    a, m = aujourdhui.year, aujourdhui.month
    for _ in range(n):
        debut = date(a, m, 1)
        suivant = date(a + (m == 12), m % 12 + 1, 1)
        fin = min(date.fromordinal(suivant.toordinal() - 1), aujourdhui)
        out.append((debut, fin))
        a, m = (a - 1, 12) if m == 1 else (a, m - 1)
    return list(reversed(out))


@dataclass
class BilanTrafic:
    connexions: int = 0
    lignes: int = 0
    acces_perdus: list[str] = field(default_factory=list)


def recuperer_trafic(
    wh: Warehouse,
    connexions: Iterable[Connexion],
    client: ClientSearchConsole,
    *,
    maintenant: datetime | None = None,
    dry_run: bool = False,
) -> BilanTrafic:
    now = maintenant or utcnow()
    bilan = BilanTrafic()
    for c in connexions:
        bilan.connexions += 1
        perdu = False
        try:
            with pipeline_run(wh, "search-console", f"{c.id}:{now.date()}", dry_run=dry_run) as ctx:
                lignes = []
                try:
                    for debut, fin in mois_recents(now.date()):
                        lignes.extend(_lignes_du_mois(client, c, debut, fin, now))
                except AccesPerdu:
                    # Décision du client (révocation chez Google) : pas un incident d'exploitation.
                    perdu = True
                    lignes = []
                ctx.nb_lignes = len(lignes)
                if lignes and not dry_run:
                    TenantScope(wh, c.tenant_id).upsert(
                        "client.client_trafic_page",
                        lignes,
                        key=("tenant_id", "site_id", "page_url", "mois"),
                    )
                bilan.lignes += len(lignes)
        except LotDejaTraite:
            continue
        if perdu:
            bilan.acces_perdus.append(c.id)
            journaliser("gsc_acces_perdu", "WARNING", connexion_id=c.id, site_id=c.site_id)
    return bilan


def _lignes_du_mois(
    client: ClientSearchConsole, c: Connexion, debut: date, fin: date, now: datetime
) -> list[dict[str, object]]:
    lignes: list[dict[str, object]] = []
    depart = 0
    while True:
        rows = client.requete(c, debut, fin, depart)
        for r in rows:
            cles = r.get("keys") or [""]
            page = str(cles[0]) if isinstance(cles, list) and cles else ""
            if not page:
                continue
            lignes.append(
                {
                    "site_id": c.site_id,
                    "page_url": page,
                    "mois": debut.isoformat(),
                    "clics": int(str(r.get("clicks", 0) or 0).split(".")[0]),
                    "impressions": int(str(r.get("impressions", 0) or 0).split(".")[0]),
                    "position_moyenne": float(str(r.get("position", 0) or 0)) or None,
                    "recupere_le": now.isoformat(),
                }
            )
        if len(rows) < TAILLE_PAGE:
            return lignes
        depart += TAILLE_PAGE
