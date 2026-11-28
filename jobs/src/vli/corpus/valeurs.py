"""Valeurs chiffrées d'un texte (durées, montants, taux), sous forme normalisée.

Sert à F5 : quand un article change, les valeurs retirées du texte (« deux mois »,
« 300 € ») sont comparées aux valeurs présentes dans les pages rattachées.
Normalisation : nombres en lettres convertis (« deux » -> 2), unités au singulier,
« euros » -> « € », espaces et séparateurs de milliers retirés.
"""

from __future__ import annotations

import re

_NOMBRES = {
    "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
    "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14,
    "quinze": 15, "seize": 16, "dix-huit": 18, "vingt": 20, "trente": 30, "quarante": 40,
    "quarante-cinq": 45, "soixante": 60, "cent": 100,
}  # fmt: skip
_UNITES = {
    "€": "€", "euro": "€", "euros": "€", "%": "%", "jour": "jour", "jours": "jour",
    "mois": "mois", "an": "an", "ans": "an", "année": "an", "années": "an", "heure": "heure",
    "heures": "heure", "semaine": "semaine", "semaines": "semaine",
}  # fmt: skip
_MOTS = "|".join(sorted((re.escape(k) for k in _NOMBRES), key=len, reverse=True))
_UNITES_RE = "|".join(sorted((re.escape(k) for k in _UNITES), key=len, reverse=True))
_VALEUR = re.compile(
    rf"(?<![\w-])(?P<n>\d[\d   .]*(?:,\d+)?|{_MOTS})\s*(?P<u>{_UNITES_RE})(?!\w)",
    re.IGNORECASE,
)
MAX_VALEURS = 200


def _nombre(brut: str) -> str | None:
    b = brut.strip().lower()
    if b in _NOMBRES:
        return str(_NOMBRES[b])
    chiffres = re.sub(r"[\s  .]", "", b).replace(",", ".")
    try:
        v = float(chiffres)
    except ValueError:
        return None
    return str(int(v)) if v.is_integer() else str(v)


def valeurs_chiffrees(texte: str) -> list[str]:
    """Valeurs normalisées, dédoublonnées, dans l'ordre d'apparition (ex. ``["2 mois"]``)."""
    out: dict[str, None] = {}
    for m in _VALEUR.finditer(texte):
        n = _nombre(m.group("n"))
        if n is None:
            continue
        out[f"{n} {_UNITES[m.group('u').lower()]}"] = None
        if len(out) >= MAX_VALEURS:
            break
    return list(out)


def valeurs_retirees(avant: str, apres: str) -> list[str]:
    restantes = set(valeurs_chiffrees(apres))
    return [v for v in valeurs_chiffrees(avant) if v not in restantes]
