"""Job quotidien du corpus : livraisons LEGI -> GCS -> raw -> staging -> marts.

Pour chaque livraison non encore traitée (un lot par fichier, ``ops.pipeline_runs``) :
1. téléchargement en flux puis archivage immuable dans le stockage brut ;
2. extraction des articles du Code du travail, Livre Ier ;
3. écriture des versions brutes (raw), de l'état dédoublonné (staging) ;
4. détection des changements et écriture de ``marts.changement_article`` ;
5. mise à jour de ``marts.dim_article`` et ``marts.dim_article_version``.
Toutes les écritures sont des upserts sur des clés naturelles : un lot rejoué après un
échec ne crée aucun doublon.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from vli.corpus.changements import (
    Changement,
    CorrectionEnPlace,
    corrections_en_place,
    detecter,
)
from vli.corpus.legi_xml import CODE_DU_TRAVAIL, VersionArticle, dans_perimetre, lire_article
from vli.corpus.source_dila import fichiers_articles, suppressions
from vli.journal import journaliser
from vli.ops import LotDejaTraite, lot_deja_reussi, pipeline_run, utcnow
from vli.providers.base import CorpusIncrement, CorpusSource
from vli.storage import StockageBrut, sha256_fichier
from vli.warehouse import Warehouse

JOB = "corpus"
SEP_SECTION = " > "


@dataclass
class BilanLot:
    increment: str
    articles_lus: int = 0
    versions_perimetre: int = 0
    changements: list[Changement] = field(default_factory=list)
    suppressions: int = 0
    corrections: list[CorrectionEnPlace] = field(default_factory=list)
    deja_traite: bool = False


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _date(v: object) -> date | None:
    """Date lue dans l'entrepôt : BigQuery renvoie des ``date`` pour les colonnes DATE,
    l'entrepôt en mémoire des chaînes ISO."""
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def charger_etat(wh: Warehouse) -> dict[str, VersionArticle]:
    etat: dict[str, VersionArticle] = {}
    for r in wh.select("staging.article_version"):
        etat[r["version_id"]] = VersionArticle(
            version_id=r["version_id"],
            article_id=r["article_id"],
            texte_id=r["texte_id"],
            num=r.get("num"),
            etat=r["etat"],
            date_debut=_date(r.get("date_debut")),
            date_fin=_date(r.get("date_fin")),
            texte_html=r.get("texte_html") or "",
            chemin_section=tuple((r.get("chemin_section") or "").split(SEP_SECTION))
            if r.get("chemin_section")
            else (),
        )
    return etat


def derniere_date_traitee(wh: Warehouse) -> date | None:
    dates = [
        d
        for r in wh.select("raw.legi_increment")
        if lot_deja_reussi(wh, JOB, r["nom"]) and (d := _date(r["date_publication"])) is not None
    ]
    return max(dates, default=None)


def traiter_increment(
    wh: Warehouse,
    stockage: StockageBrut,
    source: CorpusSource,
    inc: CorpusIncrement,
    *,
    dry_run: bool = False,
    texte_id: str = CODE_DU_TRAVAIL,
) -> BilanLot:
    bilan = BilanLot(increment=inc.nom)
    try:
        with (
            pipeline_run(wh, JOB, inc.nom, dry_run=dry_run) as ctx,
            tempfile.TemporaryDirectory(prefix="vli-legi-") as tmp,
        ):
            archive = source.telecharger(inc, Path(tmp))
            chemin_brut = f"legi/{inc.date_publication:%Y/%m/%d}/{inc.nom}"
            maintenant = utcnow().isoformat()

            versions: list[VersionArticle] = []
            rows_raw = []
            for nom_membre, xml in fichiers_articles(archive, texte_id):
                bilan.articles_lus += 1
                v = lire_article(xml)
                if v is None or not dans_perimetre(v, texte_id):
                    continue
                versions.append(v)
                rows_raw.append(
                    {
                        "version_id": v.version_id,
                        "article_id": v.article_id,
                        "texte_id": v.texte_id,
                        "num": v.num,
                        "etat": v.etat,
                        "date_debut": _iso(v.date_debut),
                        "date_fin": _iso(v.date_fin),
                        "texte_html": v.texte_html,
                        "chemin_section": SEP_SECTION.join(v.chemin_section),
                        "increment": inc.nom,
                        "chemin_gcs": f"{chemin_brut}#{nom_membre}",
                        "recu_le": maintenant,
                    }
                )
            bilan.versions_perimetre = len(versions)
            bilan.suppressions = len(suppressions(archive))

            etat = charger_etat(wh)
            bilan.changements = detecter(etat, versions, inc.date_publication, complet=inc.complet)
            # Rédaction d'une version connue corrigée sans nouvel identifiant : pas d'alerte
            # client, mais signalement pour revue humaine (journal, après le lot).
            bilan.corrections = corrections_en_place(etat, versions)
            ctx.nb_lignes = len(versions)
            ctx.details = {"changements": len(bilan.changements)}
            if dry_run:
                return bilan

            uri = stockage.ecrire_fichier(chemin_brut, archive)
            wh.upsert(
                "raw.legi_increment",
                [
                    {
                        "nom": inc.nom,
                        "date_publication": inc.date_publication.isoformat(),
                        "complet": inc.complet,
                        "chemin_gcs": uri,
                        "sha256": sha256_fichier(archive),
                        "taille_octets": archive.stat().st_size,
                        "recu_le": maintenant,
                    }
                ],
                key=("nom",),
            )
            wh.upsert("raw.legi_article_version", rows_raw, key=("version_id", "increment"))
            # Ordre volontaire : les changements sont écrits AVANT l'état. Si le lot échoue
            # entre les deux, la reprise recalcule les mêmes changements (mêmes identifiants)
            # à partir de l'état inchangé.
            _ecrire_changements(wh, bilan.changements, inc.nom, maintenant)
            _ecrire_etat(wh, versions, inc.nom, maintenant)
    except LotDejaTraite:
        bilan.deja_traite = True
        return bilan

    for corr in bilan.corrections:
        journaliser(
            "correction_en_place",
            "WARNING",
            version_id=corr.version_id,
            num=corr.num,
            increment=inc.nom,
            diff=corr.diff_unifie[:2000],
        )
    for c in bilan.changements:
        journaliser(
            "changement_article",
            article_id=c.article_id,
            num=c.num,
            type=c.type,
            date_effet=_iso(c.date_effet),
            increment=inc.nom,
            dry_run=dry_run,
        )
    return bilan


def _ecrire_etat(wh: Warehouse, versions: list[VersionArticle], inc: str, maintenant: str) -> None:
    if not versions:
        return
    wh.upsert(
        "staging.article_version",
        [
            {
                "version_id": v.version_id,
                "article_id": v.article_id,
                "texte_id": v.texte_id,
                "num": v.num,
                "etat": v.etat,
                "date_debut": _iso(v.date_debut),
                "date_fin": _iso(v.date_fin),
                "texte_html": v.texte_html,
                "texte": v.texte,
                "texte_sha256": _sha(v.texte),
                "livre": v.livre,
                "titre": next((s for s in v.chemin_section if s.lower().startswith("titre")), None),
                "chapitre": next(
                    (s for s in v.chemin_section if s.lower().startswith("chapitre")), None
                ),
                "chemin_section": SEP_SECTION.join(v.chemin_section),
                "increment": inc,
                "maj_le": maintenant,
            }
            for v in versions
        ],
        key=("version_id",),
    )
    wh.upsert(
        "marts.dim_article_version",
        [
            {
                "version_id": v.version_id,
                "article_id": v.article_id,
                "num": v.num,
                "etat": v.etat,
                "date_debut": _iso(v.date_debut),
                "date_fin": _iso(v.date_fin),
                "texte": v.texte,
                "texte_sha256": _sha(v.texte),
                "maj_le": maintenant,
            }
            for v in versions
        ],
        key=("version_id",),
    )
    actualiser_versions_courantes(wh, maintenant, {v.article_id for v in versions})


def actualiser_versions_courantes(
    wh: Warehouse, maintenant: str, articles: set[str] | None = None
) -> int:
    """Met à jour ``marts.dim_article`` : la version courante d'un article est la plus récente
    déjà entrée en vigueur, à défaut la plus récente connue.

    ``articles`` vaut ``None`` pour réexaminer tout le corpus : c'est ce qui fait entrer en
    vigueur, le jour venu, une réforme publiée à l'avance (état VIGUEUR_DIFF) sans que la DILA
    republie l'article. Seules les lignes qui changent sont écrites ; renvoie leur nombre.
    """
    etat = charger_etat(wh)
    aujourd_hui = date.fromisoformat(maintenant[:10])
    par_article: dict[str, list[VersionArticle]] = {}
    for v in etat.values():
        if articles is None or v.article_id in articles:
            par_article.setdefault(v.article_id, []).append(v)
    connues = {
        r["article_id"]: r.get("version_courante_id") for r in wh.select("marts.dim_article")
    }
    lignes = []
    for aid, vs in par_article.items():
        vs = sorted(vs, key=lambda x: x.date_debut or date.min)
        en_vigueur = [x for x in vs if x.date_debut is None or x.date_debut <= aujourd_hui]
        courante = (en_vigueur or vs)[-1]
        if articles is None and connues.get(aid) == courante.version_id:
            continue
        lignes.append(
            {
                "article_id": aid,
                "texte_id": courante.texte_id,
                "num": courante.num,
                "livre": courante.livre,
                "titre": next(
                    (s for s in courante.chemin_section if s.lower().startswith("titre")), None
                ),
                "chapitre": next(
                    (s for s in courante.chemin_section if s.lower().startswith("chapitre")), None
                ),
                "version_courante_id": courante.version_id,
                "maj_le": maintenant,
            }
        )
    if lignes:
        wh.upsert("marts.dim_article", lignes, key=("article_id",))
    return len(lignes)


def _ecrire_changements(
    wh: Warehouse, changements: list[Changement], inc: str, maintenant: str
) -> None:
    if not changements:
        return
    wh.upsert(
        "marts.changement_article",
        [
            {
                "changement_id": c.changement_id,
                "article_id": c.article_id,
                "num": c.num,
                "version_avant_id": c.version_avant_id,
                "version_apres_id": c.version_apres_id,
                "type": c.type,
                "date_publication": c.date_publication.isoformat(),
                "date_effet": _iso(c.date_effet),
                "diff_resume": c.diff_resume,
                "diff_unifie": c.diff_unifie,
                "valeurs_retirees": list(c.valeurs_retirees),
                "increment": inc,
                "detecte_le": maintenant,
            }
            for c in changements
        ],
        key=("changement_id",),
    )


def _sha(texte: str) -> str:
    import hashlib

    return hashlib.sha256(texte.encode()).hexdigest()


def corpus_quotidien(
    wh: Warehouse, stockage: StockageBrut, source: CorpusSource, *, dry_run: bool = False
) -> list[BilanLot]:
    """Traite, dans l'ordre, toutes les livraisons postérieures à la dernière traitée."""
    depuis = derniere_date_traitee(wh)
    bilans = []
    for inc in source.list_increments(depuis):
        bilan = traiter_increment(wh, stockage, source, inc, dry_run=dry_run)
        if not bilan.deja_traite:  # lot déjà réussi : écarté avant tout téléchargement
            bilans.append(bilan)
    if not dry_run:
        # Chaque jour, même sans livraison : les réformes dont la date d'effet est atteinte
        # deviennent la version courante de leur article.
        n = actualiser_versions_courantes(wh, utcnow().isoformat())
        if n:
            journaliser("versions_courantes_actualisees", articles=n)
    return bilans
