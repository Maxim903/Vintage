"""Repérage des citations explicites d'articles du Code du travail dans un texte.

Formes reconnues : « article L. 1221-19 », « art. L.1221-19 », « L1221-19 », « R. 1234-1-2 »,
« D 1234-5 », « R* 1234-1 », listes (« L. 1234-1, L. 1234-2 et L. 1234-3 ») et bornes de
plages (« L. 1234-1 à L. 1234-3 » : seules les bornes sont citées explicitement).

Les numéros à quatre chiffres existent aussi dans d'autres codes (santé publique,
transports…). Une citation suivie de près d'une mention d'un autre code est écartée ;
suivie de « code du travail » (ou « C. trav. »), elle est certaine ; sinon sa confiance
est légèrement réduite. Le rattachement à un article réel se fait ensuite contre le corpus.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_CITATION = re.compile(
    r"(?<![A-Za-z0-9])(?P<type>[LRD])\s?\*?\s?\.?\s?(?P<num>\d{4}(?:-\d{1,3}){1,3})(?![\d-])"
)
_APRES = 90
_AUTRE_CODE = re.compile(
    r"\b(?:code\s+(?:de\s+la|de\s+l['’]|des|de|du)\s+(?!travail\b)[a-zéèêàâîôûç]+"
    r"|C\.?\s?(?:S\.?S|S\.?P|com|civ|pén|rur|éduc|transp)\b"
    r"|CSS|CSP)",
    re.I,
)
_CODE_TRAVAIL = re.compile(r"\bcode\s+du\s+travail\b|\bC\.?\s?trav\b", re.I)
_FIN_PHRASE = re.compile(r"[.;!?]\s|\n")
# Points d'abréviation à ne pas prendre pour une fin de phrase (« L. 1234-5 », « C. trav. »).
_ABREVIATION = re.compile(r"\b(?:[LRDC]|art|al|cf|ex|trav|civ|com)\.", re.I)

CONFIANCE_CODE_NOMME = 1.0
CONFIANCE_PAR_DEFAUT = 0.9


@dataclass(frozen=True)
class Citation:
    num: str  # forme normalisée, identique à la balise NUM de LEGI (ex. « L1221-19 »)
    extrait: str
    position: int
    confiance: float


def _contexte_apres(texte: str, fin: int) -> str:
    """Suite immédiate de la citation, jusqu'à la fin de la phrase (au plus ``_APRES`` car.)."""
    suite = texte[fin : fin + _APRES]
    neutre = _ABREVIATION.sub(lambda m: m.group(0)[:-1] + " ", suite)
    m = _FIN_PHRASE.search(neutre)
    return suite[: m.start()] if m else suite


def extraire_citations(texte: str) -> list[Citation]:
    out: dict[str, Citation] = {}
    for m in _CITATION.finditer(texte):
        apres = _contexte_apres(texte, m.end())
        # La mention du code porte sur la fin de l'énumération : « L. 1110-4 et L. 1111-2 du
        # code de la santé publique ». On regarde donc la suite jusqu'à la fin de la phrase.
        autre = _AUTRE_CODE.search(apres)
        travail = _CODE_TRAVAIL.search(apres)
        if autre and (not travail or autre.start() < travail.start()):
            continue
        num = f"{m.group('type')}{m.group('num')}"
        confiance = CONFIANCE_CODE_NOMME if travail else CONFIANCE_PAR_DEFAUT
        precedent = out.get(num)
        if precedent is None or confiance > precedent.confiance:
            debut = max(0, m.start() - 40)
            extrait = " ".join(texte[debut : m.end() + 40].split())
            out[num] = Citation(num=num, extrait=extrait, position=m.start(), confiance=confiance)
    return sorted(out.values(), key=lambda c: c.position)
