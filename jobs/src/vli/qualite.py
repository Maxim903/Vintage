"""Mesure de la qualité des alertes et du rattachement (§15).

1. Précision des alertes (retours clients) : une alerte « Traitée » est jugée pertinente,
   « Non pertinente » ne l'est pas ; « À traiter » n'est pas comptée. Ventilée par méthode
   de rattachement et par marquage « à vérifier ». Critère de passage de la phase 2 :
   précision ≥ 85 % (seuil provisoire, docs/decisions.md).
2. Évaluation sur jeu annoté (relu par un juriste) : précision et rappel du rattachement
   page -> article, avant tout changement de méthode, de modèle ou de prompt
   (non-régression, §15.2).
Les mesures sont agrégées pour piloter le produit ; elles ne sont jamais exposées à un
autre client.
"""

from __future__ import annotations

import csv
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from vli.ops import utcnow
from vli.warehouse import Row, TenantScope, Warehouse

SEUIL_PRECISION = 0.85
STATUTS_JUGES = {"TRAITEE": True, "NON_PERTINENTE": False}


@dataclass(frozen=True)
class Mesure:
    metrique: str
    perimetre: str
    valeur: float | None
    effectif: int


def _ratio(ok: int, n: int) -> float | None:
    return ok / n if n else None


def precision_alertes(wh: Warehouse, tenants: Iterable[str]) -> list[Mesure]:
    groupes: dict[str, list[bool]] = {}
    for t in tenants:
        scope = TenantScope(wh, t)
        methodes: dict[tuple[str, str], set[str]] = {}
        for lien in scope.select("client.client_page_notion"):
            methodes.setdefault((lien["page_url"], lien["article_id"]), set()).add(lien["methode"])
        for a in scope.select("client.client_alerte"):
            juge = STATUTS_JUGES.get(str(a.get("statut")))
            if juge is None:
                continue
            cles = ["global", f"a_verifier={bool(a.get('a_verifier'))}"]
            m = methodes.get((a["page_url"], a["article_id"]), set())
            cles.append("methode=" + ("CITATION_EXPLICITE" if "CITATION_EXPLICITE" in m else "LLM"))
            for k in cles:
                groupes.setdefault(k, []).append(juge)
    return [
        Mesure("precision_alertes", k, _ratio(sum(v), len(v)), len(v))
        for k, v in sorted(groupes.items())
    ]


@dataclass(frozen=True)
class CasAnnote:
    page_url: str
    texte: str
    attendus: frozenset[str]  # numéros d'articles (ex. « L1221-19 ») que la page traite


def lire_jeu(chemin: Path) -> list[CasAnnote]:
    """CSV ``page_url;texte;articles_attendus`` (numéros séparés par des virgules)."""
    with chemin.open(encoding="utf-8", newline="") as f:
        return [
            CasAnnote(
                r["page_url"],
                r["texte"],
                frozenset(
                    x.strip().replace(" ", "").replace(".", "")
                    for x in r["articles_attendus"].split(",")
                    if x.strip()
                ),
            )
            for r in csv.DictReader(f, delimiter=";")
        ]


def evaluer(
    cas: Iterable[CasAnnote], predire: Callable[[CasAnnote], set[str]], jeu: str
) -> list[Mesure]:
    vrais = predits = attendus = 0
    n = 0
    for c in cas:
        n += 1
        p = predire(c)
        vrais += len(p & c.attendus)
        predits += len(p)
        attendus += len(c.attendus)
    return [
        Mesure("precision_rattachement", f"jeu={jeu}", _ratio(vrais, predits), predits),
        Mesure("rappel_rattachement", f"jeu={jeu}", _ratio(vrais, attendus), attendus),
    ]


def enregistrer(wh: Warehouse, mesures: Iterable[Mesure], version_prompt: str | None = None) -> int:
    maintenant = utcnow().isoformat()
    rows: list[Row] = [
        {
            "mesure_le": maintenant,
            "metrique": m.metrique,
            "perimetre": m.perimetre,
            "valeur": m.valeur,
            "effectif": m.effectif,
            "version_prompt": version_prompt,
        }
        for m in mesures
    ]
    return wh.insert_rows("ops.qualite_mesure", rows)
