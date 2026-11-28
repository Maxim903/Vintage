"""Rattachement d'une page client : page -> notion -> version d'article.

1. Citations explicites résolues contre le corpus (``methode = CITATION_EXPLICITE``).
2. Complément par le LLM, limité aux notions connues (``methode = LLM``) ; chaque notion
   retenue est rattachée aux versions en vigueur des articles dont elle est extraite.
Les lignes portent l'empreinte du contenu de la page : seules celles qui correspondent au
contenu courant sont valides, ce qui évite toute suppression lors d'un nouveau crawl.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from vli.costs import PaidCallGuard
from vli.journal import journaliser
from vli.llm import SEUIL_CONFIANCE_DEFAUT, LlmSortieInvalide, executer_tache
from vli.providers.base import PaidProvider
from vli.rattachement.citations import extraire_citations
from vli.rattachement.taches import TACHE_RATTACHEMENT, TEXTE_PAGE_MAX_CARACTERES
from vli.warehouse import Row, Warehouse

MAX_CANDIDATS = 400


@dataclass
class Referentiel:
    """Vue du corpus utile au rattachement (articles en vigueur et notions)."""

    par_num: dict[str, tuple[str, str]] = field(default_factory=dict)  # num -> (article, version)
    notions: dict[str, str] = field(default_factory=dict)  # notion_id -> libellé
    articles_par_notion: dict[str, list[tuple[str, str]]] = field(default_factory=dict)

    def candidats(self) -> str:
        items = sorted(self.notions.items(), key=lambda kv: kv[1])[:MAX_CANDIDATS]
        return "\n".join(f"{nid} : {lib}" for nid, lib in items)


def charger_referentiel(wh: Warehouse) -> Referentiel:
    ref = Referentiel()
    courante_par_article: dict[str, str] = {}
    for a in wh.select("marts.dim_article"):
        if a.get("num") and a.get("version_courante_id"):
            num = str(a["num"]).replace("*", "")
            ref.par_num[num] = (a["article_id"], a["version_courante_id"])
            courante_par_article[a["article_id"]] = a["version_courante_id"]
    article_de_version = {
        v["version_id"]: v["article_id"] for v in wh.select("marts.dim_article_version")
    }
    for n in wh.select("marts.dim_notion"):
        ref.notions[n["notion_id"]] = n["libelle"]
    for e in wh.select("marts.fait_extraction"):
        if not e.get("notion_id") or e.get("statut_validation") == "REJETE":
            continue
        aid = article_de_version.get(e["article_version_id"])
        if aid and aid in courante_par_article:
            paire = (aid, courante_par_article[aid])
            liste = ref.articles_par_notion.setdefault(e["notion_id"], [])
            if paire not in liste:
                liste.append(paire)
    return ref


@dataclass
class ResultatRattachement:
    lignes: list[Row]
    citations_hors_corpus: list[str]
    en_revue: bool = False


def rattacher_page(
    ref: Referentiel,
    *,
    site_id: str,
    page_url: str,
    titre: str | None,
    texte: str,
    contenu_sha256: str,
    maintenant: str,
    guard: PaidCallGuard | None = None,
    provider: PaidProvider | None = None,
    tenant_id: str | None = None,
    seuil: float = SEUIL_CONFIANCE_DEFAUT,
) -> ResultatRattachement:
    base = {
        "site_id": site_id,
        "page_url": page_url,
        "contenu_sha256": contenu_sha256,
        "detecte_le": maintenant,
    }
    lignes: list[Row] = []
    hors_corpus: list[str] = []
    for c in extraire_citations(texte):
        cible = ref.par_num.get(c.num)
        if cible is None:
            hors_corpus.append(c.num)  # hors périmètre, ou numéro abrogé/inexistant (F5)
            continue
        lignes.append(
            {
                **base,
                "notion_id": None,
                "article_id": cible[0],
                "article_version_id": cible[1],
                "score_rattachement": c.confiance,
                "methode": "CITATION_EXPLICITE",
                "citation": c.extrait,
                "modele_llm": None,
                "version_prompt": None,
            }
        )

    en_revue = False
    if guard is not None and provider is not None and ref.notions:
        try:
            out = executer_tache(
                guard,
                provider,
                TACHE_RATTACHEMENT,
                {
                    "candidats": ref.candidats(),
                    "url": page_url,
                    "titre": titre or "",
                    "texte": texte[:TEXTE_PAGE_MAX_CARACTERES],
                },
                tenant_id=tenant_id,
                seuil=seuil,
            )
        except LlmSortieInvalide as exc:
            en_revue = True
            journaliser(
                "llm_revue",
                "WARNING",
                tache=TACHE_RATTACHEMENT.prompt_id,
                page_url=page_url,
                erreur=str(exc)[:300],
            )
            out = None
        if out is not None:
            for r in out.valeur.rattachements:
                if r.notion_id not in ref.notions:
                    continue  # identifiant inventé par le modèle : ignoré
                for article_id, version_id in ref.articles_par_notion.get(r.notion_id, []):
                    lignes.append(
                        {
                            **base,
                            "notion_id": r.notion_id,
                            "article_id": article_id,
                            "article_version_id": version_id,
                            "score_rattachement": r.confiance,
                            "methode": "LLM",
                            "citation": r.justification[:300],
                            "modele_llm": out.modele,
                            "version_prompt": out.version_prompt,
                        }
                    )
    return ResultatRattachement(lignes=lignes, citations_hors_corpus=hors_corpus, en_revue=en_revue)
