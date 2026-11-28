"""Détection des changements d'articles entre l'état connu et un incrément LEGI.

Règles :
- archive complète (chargement initial) : aucun changement émis, l'état est seulement constitué ;
- nouvelle version d'un article déjà connu -> MODIFICATION (avant = version précédente) ;
- nouvel article -> CREATION ;
- version passée à l'état ABROGE / ABROGE_DIFF sans version suivante -> ABROGATION ;
- la date d'effet peut être future (états *_DIFF) : réformes publiées mais pas encore en vigueur ;
- une version déjà close avant la publication (historique republié) n'est pas un changement.
L'identifiant d'un changement est déterministe : rejouer un incrément ne crée pas de doublon.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from vli.corpus.legi_xml import VersionArticle

ETATS_ABROGATION = {"ABROGE", "ABROGE_DIFF", "ANNULE", "PERIME", "TRANSFERE"}
# Version prévue mais jamais entrée en vigueur : conservée, mais ignorée pour la détection.
ETATS_IGNORES = {"MODIFIE_MORT_NE"}
_MOT_RE = re.compile(r"\w+(?:[.,]\d+)*", re.UNICODE)
_MONTANT_RE = re.compile(r"\d[\d  .,]*\s?(?:€|euros?|%|jours?|mois|ans?|heures?|semaines?)", re.I)


@dataclass(frozen=True)
class Changement:
    changement_id: str
    article_id: str
    num: str | None
    version_avant_id: str | None
    version_apres_id: str | None
    type: str  # MODIFICATION | ABROGATION | CREATION
    date_publication: date
    date_effet: date | None
    diff_resume: str
    diff_unifie: str


def identifiant(article_id: str, avant: str | None, apres: str | None, type_: str) -> str:
    brut = "|".join([article_id, avant or "", apres or "", type_])
    return hashlib.sha256(brut.encode()).hexdigest()[:32]


def differentiel(avant: str, apres: str) -> tuple[str, str]:
    """Renvoie (résumé factuel, diff unifié) entre deux textes bruts. Aucune interprétation."""
    mots_a, mots_b = _MOT_RE.findall(avant), _MOT_RE.findall(apres)
    sm = difflib.SequenceMatcher(a=mots_a, b=mots_b, autojunk=False)
    ajoutes = supprimes = 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op in ("replace", "delete"):
            supprimes += i2 - i1
        if op in ("replace", "insert"):
            ajoutes += j2 - j1
    unifie = "\n".join(
        difflib.unified_diff(
            avant.splitlines(), apres.splitlines(), "version_avant", "version_apres", lineterm=""
        )
    )
    resume = f"Rédaction modifiée : {ajoutes} mot(s) ajouté(s), {supprimes} mot(s) supprimé(s)."
    m_avant = set(m.strip() for m in _MONTANT_RE.findall(avant))
    m_apres = set(m.strip() for m in _MONTANT_RE.findall(apres))
    if m_avant != m_apres:
        retires = sorted(m_avant - m_apres)
        nouveaux = sorted(m_apres - m_avant)
        if retires or nouveaux:
            resume += (
                f" Valeurs chiffrées retirées : {', '.join(retires) or 'aucune'} ;"
                f" ajoutées : {', '.join(nouveaux) or 'aucune'}."
            )
    if not ajoutes and not supprimes:
        resume = "Texte inchangé (métadonnées de version modifiées)."
    return resume, unifie


def _precedente(v: VersionArticle, versions: Iterable[VersionArticle]) -> VersionArticle | None:
    candidates = [
        x
        for x in versions
        if x.article_id == v.article_id
        and x.version_id != v.version_id
        and x.date_debut is not None
        and v.date_debut is not None
        and x.date_debut < v.date_debut
    ]
    return max(candidates, key=lambda x: x.date_debut or date.min, default=None)


def detecter(
    etat: Mapping[str, VersionArticle],
    increment: Iterable[VersionArticle],
    date_publication: date,
    *,
    complet: bool = False,
) -> list[Changement]:
    """Compare l'incrément à l'état connu (version_id -> version)."""
    nouvelles = {v.version_id: v for v in increment if v.etat not in ETATS_IGNORES}
    etat = {k: v for k, v in etat.items() if v.etat not in ETATS_IGNORES}
    if complet:
        return []
    toutes = {**etat, **nouvelles}
    articles_connus = {v.article_id for v in etat.values()}
    out: dict[str, Changement] = {}

    for v in nouvelles.values():
        if v.version_id in etat:
            continue
        if v.date_fin is not None and v.date_fin < date_publication:
            # Version historique déjà close (la DILA republie tout l'historique d'un
            # article touché) : ce n'est pas un changement nouveau.
            continue
        prec = _precedente(v, toutes.values())
        if prec is None and v.article_id not in articles_connus:
            cid = identifiant(v.article_id, None, v.version_id, "CREATION")
            out[cid] = Changement(
                cid,
                v.article_id,
                v.num,
                None,
                v.version_id,
                "CREATION",
                date_publication,
                v.date_debut,
                "Nouvel article.",
                "",
            )
        elif prec is not None:
            resume, unifie = differentiel(prec.texte, v.texte)
            cid = identifiant(v.article_id, prec.version_id, v.version_id, "MODIFICATION")
            out[cid] = Changement(
                cid,
                v.article_id,
                v.num,
                prec.version_id,
                v.version_id,
                "MODIFICATION",
                date_publication,
                v.date_debut,
                resume,
                unifie,
            )

    for v in nouvelles.values():
        ancien = etat.get(v.version_id)
        devient_abrogee = v.etat in ETATS_ABROGATION and (
            ancien is None or ancien.etat not in ETATS_ABROGATION
        )
        if not devient_abrogee:
            continue
        a_un_successeur = any(
            x.article_id == v.article_id
            and x.date_debut is not None
            and v.date_debut is not None
            and x.date_debut > v.date_debut
            for x in toutes.values()
        )
        if a_un_successeur:
            continue
        cid = identifiant(v.article_id, v.version_id, None, "ABROGATION")
        out[cid] = Changement(
            cid,
            v.article_id,
            v.num,
            v.version_id,
            None,
            "ABROGATION",
            date_publication,
            v.date_fin,
            "Article transféré." if v.etat == "TRANSFERE" else "Article abrogé.",
            "",
        )
    return sorted(out.values(), key=lambda c: (c.article_id, c.type))


_MOT_NORME = re.compile(r"\w+", re.UNICODE)


def mots_normalises(texte: str) -> str:
    """Suite de mots sans espaces ni ponctuation : « 1 er » et « 1er » sont identiques."""
    return "".join(_MOT_NORME.findall(texte.casefold()))


@dataclass(frozen=True)
class CorrectionEnPlace:
    version_id: str
    article_id: str
    num: str | None
    diff_unifie: str


def corrections_en_place(
    etat: Mapping[str, VersionArticle], increment: Iterable[VersionArticle]
) -> list[CorrectionEnPlace]:
    """Versions déjà connues dont la rédaction change sans nouvel identifiant LEGI.

    La DILA corrige parfois une version existante. Sur données réelles, ces corrections
    sont typographiques (espaces, « 1 er » -> « 1er ») : elles ne déclenchent pas d'alerte
    client, mais celles qui modifient les mots sont signalées pour revue humaine.
    """
    out = []
    for v in increment:
        ancien = etat.get(v.version_id)
        if ancien is None or mots_normalises(ancien.texte) == mots_normalises(v.texte):
            continue
        _, unifie = differentiel(ancien.texte, v.texte)
        out.append(CorrectionEnPlace(v.version_id, v.article_id, v.num, unifie))
    return out
