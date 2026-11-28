"""Lecture des variables d'environnement sensibles.

Terraform dépose une valeur provisoire (« a-renseigner ») dans chaque secret tant que la
vraie valeur n'a pas été ajoutée : elle est traitée comme absente, avec un message clair.
"""

from __future__ import annotations

import os

VALEUR_PROVISOIRE = "a-renseigner"


class ConfigurationManquante(RuntimeError):
    pass


def requise(nom: str) -> str:
    valeur = os.environ.get(nom, "")
    if not valeur or valeur == VALEUR_PROVISOIRE:
        raise ConfigurationManquante(
            f"{nom} n'est pas renseigné (voir docs/exploitation.md, section Secrets)"
        )
    return valeur
