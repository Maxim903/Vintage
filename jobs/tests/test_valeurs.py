import pytest

from vli.corpus.valeurs import valeurs_chiffrees, valeurs_retirees


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("une durée maximale de deux mois", ["2 mois"]),
        ("une durée maximale de 2 mois", ["2 mois"]),
        ("une indemnité de 1 500 euros et 10 %", ["1500 €", "10 %"]),
        ("trois jours puis 3 jours", ["3 jour"]),
        ("taux de 0,5 %", ["0.5 %"]),
        ("L. 1234-5 du code ; 75001 Paris", []),
        ("un an et quinze jours", ["1 an", "15 jour"]),
    ],
)
def test_valeurs_normalisees(texte, attendu):
    assert valeurs_chiffrees(texte) == attendu


def test_valeurs_retirees():
    avant = "Durée de deux mois, renouvelable une fois ; préavis de 15 jours."
    apres = "Durée de 3 mois, renouvelable une fois ; préavis de quinze jours."
    assert valeurs_retirees(avant, apres) == ["2 mois"]
