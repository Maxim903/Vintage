"""Extraction des notions juridiques des articles en vigueur (``marts.dim_notion``,
``marts.fait_extraction``).

Incrémental : une version d'article déjà traitée avec la même version de prompt n'est
jamais renvoyée au LLM. Sous le seuil de confiance, l'extraction est ``A_REVOIR``.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass, field

from vli.costs import PaidCallGuard
from vli.journal import journaliser
from vli.llm import SEUIL_CONFIANCE_DEFAUT, LlmSortieInvalide, executer_tache
from vli.ops import utcnow
from vli.providers.base import PaidProvider
from vli.rattachement.taches import TACHE_NOTIONS
from vli.warehouse import Warehouse

TEXTE_ARTICLE_MAX = 12000


def normaliser_libelle(libelle: str) -> str:
    s = unicodedata.normalize("NFKC", libelle).strip().lower()
    return " ".join(s.replace("’", "'").split())


def notion_id(libelle: str) -> str:
    return "N" + hashlib.sha256(normaliser_libelle(libelle).encode()).hexdigest()[:15]


@dataclass
class BilanNotions:
    articles_a_traiter: int = 0
    articles_traites: int = 0
    deja_extraits: int = 0
    en_revue: int = 0
    notions: set[str] = field(default_factory=set)


def versions_courantes(wh: Warehouse) -> list[dict[str, object]]:
    versions = {r["version_id"]: r for r in wh.select("marts.dim_article_version")}
    out = []
    for a in wh.select("marts.dim_article"):
        v = versions.get(a.get("version_courante_id"))
        if v and v.get("texte"):
            out.append({"article_id": a["article_id"], "num": a.get("num"), **v})
    return sorted(out, key=lambda r: str(r.get("num")))


def enregistrer_prompt(wh: Warehouse, modele: str) -> None:
    t = TACHE_NOTIONS
    wh.upsert(
        "marts.ref_modele_prompt",
        [
            {
                "prompt_id": t.prompt_id,
                "version_prompt": t.version_prompt,
                "modele": modele,
                "systeme": t.systeme,
                "gabarit": t.gabarit,
                "schema_json": json.dumps(t.schema.model_json_schema(), ensure_ascii=False),
                "cree_le": utcnow().isoformat(),
            }
        ],
        key=("prompt_id", "version_prompt", "modele"),
    )


def extraire_notions(
    wh: Warehouse,
    guard: PaidCallGuard,
    provider: PaidProvider,
    *,
    limite: int | None = None,
    seuil: float = SEUIL_CONFIANCE_DEFAUT,
) -> BilanNotions:
    bilan = BilanNotions()
    deja = {
        r["article_version_id"]
        for r in wh.select(
            "marts.fait_extraction", {"version_prompt": TACHE_NOTIONS.version_prompt}
        )
    }
    a_traiter = [v for v in versions_courantes(wh) if v["version_id"] not in deja]
    bilan.deja_extraits = len(deja)
    if limite is not None:
        a_traiter = a_traiter[:limite]
    bilan.articles_a_traiter = len(a_traiter)
    if not guard.dry_run:
        enregistrer_prompt(wh, getattr(provider, "modele", provider.name))

    for v in a_traiter:
        try:
            out = executer_tache(
                guard,
                provider,
                TACHE_NOTIONS,
                {"num": str(v["num"]), "texte": str(v["texte"])[:TEXTE_ARTICLE_MAX]},
                seuil=seuil,
            )
        except LlmSortieInvalide as exc:
            bilan.en_revue += 1
            journaliser(
                "llm_revue",
                "WARNING",
                tache=TACHE_NOTIONS.prompt_id,
                version_id=v["version_id"],
                erreur=str(exc)[:300],
            )
            continue
        if out is None:  # dry-run
            continue
        maintenant = out.genere_le.isoformat()
        notions, extractions = [], []
        for n in out.valeur.notions:
            nid = notion_id(n.libelle)
            bilan.notions.add(nid)
            notions.append(
                {
                    "notion_id": nid,
                    "libelle": normaliser_libelle(n.libelle),
                    "situation_de_vie": n.situation_de_vie,
                    "cree_le": maintenant,
                }
            )
            extractions.append(
                {
                    "extraction_id": hashlib.sha256(
                        f"{v['version_id']}|{out.version_prompt}|{nid}".encode()
                    ).hexdigest()[:32],
                    "article_version_id": v["version_id"],
                    "notion_id": nid,
                    "notion_libelle": normaliser_libelle(n.libelle),
                    "situation_de_vie": n.situation_de_vie,
                    "score_confiance": out.confiance,
                    "modele_llm": out.modele,
                    "version_prompt": out.version_prompt,
                    "extrait_le": maintenant,
                    "statut_validation": "A_REVOIR" if out.a_verifier else "AUTO",
                    "valide_par": None,
                }
            )
        if not extractions:
            # Article sans notion : on trace quand même le passage pour ne pas le repayer.
            extractions.append(
                {
                    "extraction_id": hashlib.sha256(
                        f"{v['version_id']}|{out.version_prompt}|-".encode()
                    ).hexdigest()[:32],
                    "article_version_id": v["version_id"],
                    "notion_id": "",
                    "notion_libelle": "",
                    "situation_de_vie": None,
                    "score_confiance": out.confiance,
                    "modele_llm": out.modele,
                    "version_prompt": out.version_prompt,
                    "extrait_le": maintenant,
                    "statut_validation": "AUTO",
                    "valide_par": None,
                }
            )
        # Notions d'abord, extractions ensuite : une extraction n'existe jamais sans sa notion.
        if notions:
            wh.upsert("marts.dim_notion", notions, key=("notion_id",))
        wh.upsert("marts.fait_extraction", extractions, key=("extraction_id",))
        bilan.articles_traites += 1
    return bilan
