from pathlib import Path

from vli.qualite import evaluer, lire_jeu, precision_alertes
from vli.rattachement.citations import extraire_citations
from vli.warehouse import InMemoryWarehouse, TenantScope

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
RACINE = Path(__file__).resolve().parents[2]


def test_precision_des_alertes_par_methode_et_a_verifier():
    wh = InMemoryWarehouse()
    for t, alertes in (
        (A, [("p1", "TRAITEE", False), ("p2", "NON_PERTINENTE", True), ("p3", "A_TRAITER", False)]),
        (B, [("p4", "TRAITEE", False), ("p5", "TRAITEE", True)]),
    ):
        sc = TenantScope(wh, t)
        for url, statut, verif in alertes:
            sc.insert_rows(
                "client.client_alerte",
                [
                    {
                        "alerte_id": url,
                        "page_url": url,
                        "article_id": "ART",
                        "statut": statut,
                        "a_verifier": verif,
                    }
                ],
            )
            sc.insert_rows(
                "client.client_page_notion",
                [
                    {
                        "page_url": url,
                        "article_id": "ART",
                        "methode": "LLM" if verif else "CITATION_EXPLICITE",
                    }
                ],
            )
    m = {x.perimetre: (x.valeur, x.effectif) for x in precision_alertes(wh, [A, B])}
    assert m["global"] == (0.75, 4)  # « À traiter » non compté
    assert m["methode=CITATION_EXPLICITE"] == (1.0, 2)
    assert m["methode=LLM"] == (0.5, 2)
    assert m["a_verifier=True"] == (0.5, 2)


def test_evaluation_du_jeu_modele():
    cas = lire_jeu(RACINE / "docs" / "qualite" / "jeu_annote_modele.csv")
    assert len(cas) == 3
    mesures = {
        m.metrique: m
        for m in evaluer(cas, lambda c: {x.num for x in extraire_citations(c.texte)}, "modele")
    }
    assert mesures["precision_rattachement"].valeur == 1.0
    assert mesures["rappel_rattachement"].valeur == 1.0
