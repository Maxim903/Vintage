"""Alertes d'impact : de la page rattachée au changement d'article, jusqu'à l'e-mail."""

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from legi_fixtures import SourceFactice, archive, article_xml, chemin_article
from test_rattachement import SiteFactice, _page

from vli.alertes.email import MENTION
from vli.alertes.generation import alerte_id, generer_alertes
from vli.alertes.job import Destinataires, alertes_du_jour
from vli.alertes.sync import synchroniser_statuts
from vli.corpus.job import corpus_quotidien
from vli.crawl import job as job_crawl
from vli.providers.fake import FakeEmailProvider
from vli.rattachement.pages import charger_referentiel
from vli.sites import Site
from vli.storage import StockageLocal
from vli.warehouse import InMemoryWarehouse, TenantScope

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
V1, V2 = "LEGIARTI000000000001", "LEGIARTI000000000002"
MAINTENANT = datetime(2026, 11, 28, 9, tzinfo=UTC)


def _livraisons():
    s = SourceFactice()
    v1 = [(V1, "VIGUEUR", "2008-06-27", "2999-01-01")]
    s.ajouter(
        "Freemium_legi_global_20261101-000000.tar.gz",
        date(2026, 11, 1),
        archive(
            {
                chemin_article(V1): article_xml(
                    V1,
                    "L1221-19",
                    "VIGUEUR",
                    "2008-06-27",
                    "2999-01-01",
                    "<p>Durée maximale de deux mois.</p>",
                    v1,
                )
            }
        ),
        complet=True,
    )
    v12 = [
        (V1, "MODIFIE", "2008-06-27", "2027-01-01"),
        (V2, "VIGUEUR_DIFF", "2027-01-01", "2999-01-01"),
    ]
    inc = archive(
        {
            chemin_article(V1): article_xml(
                V1,
                "L1221-19",
                "MODIFIE",
                "2008-06-27",
                "2027-01-01",
                "<p>Durée maximale de deux mois.</p>",
                v12,
            ),
            chemin_article(V2): article_xml(
                V2,
                "L1221-19",
                "VIGUEUR_DIFF",
                "2027-01-01",
                "2999-01-01",
                "<p>Durée maximale de trois mois.</p>",
                v12,
            ),
        }
    )
    return s, inc


def _tranche_verticale(tmp_path: Path, monkeypatch, tenant=A, avec_trafic=True, pages=None):
    """Corpus initial -> crawl d'un site -> changement d'article publié par la DILA."""
    wh, st = InMemoryWarehouse(), StockageLocal(tmp_path)
    source, inc = _livraisons()
    corpus_quotidien(wh, st, source)
    site = SiteFactice(
        pages
        or {
            "https://a.fr/essai": _page(
                "La période d'essai (article L. 1221-19 du code du travail)."
            ),
            "https://a.fr/cdd": _page("Le CDD et l'essai : voir L. 1221-19."),
            "https://a.fr/autre": _page("Rien sur le Code du travail."),
        }
    )
    monkeypatch.setattr(job_crawl, "lot_du_site", lambda s: f"{s.id}:S1")
    job_crawl.crawler_site(
        wh,
        st,
        Site("S1", tenant, "https://a.fr", "https://a.fr/sitemap_index.xml"),
        charger_referentiel(wh),
        recup=site,
    )
    if avec_trafic:
        TenantScope(wh, tenant).insert_rows(
            "client.client_trafic_page",
            [
                {
                    "site_id": "S1",
                    "page_url": "https://a.fr/cdd",
                    "mois": "2026-10-01",
                    "clics": 900,
                    "impressions": 1,
                    "recupere_le": "x",
                },
                {
                    "site_id": "S1",
                    "page_url": "https://a.fr/essai",
                    "mois": "2026-10-01",
                    "clics": 40,
                    "impressions": 1,
                    "recupere_le": "x",
                },
                {
                    "site_id": "S1",
                    "page_url": "https://a.fr/essai",
                    "mois": "2025-01-01",
                    "clics": 9999,
                    "impressions": 1,
                    "recupere_le": "x",
                },  # hors fenêtre de 90 jours
            ],
        )
    source.ajouter("LEGI_20261127-213000.tar.gz", date(2026, 11, 27), inc)
    corpus_quotidien(wh, st, source)
    return wh


def test_tranche_verticale_alerte_et_email(tmp_path, monkeypatch):
    wh = _tranche_verticale(tmp_path, monkeypatch)
    email = FakeEmailProvider()
    bilan = alertes_du_jour(
        wh,
        [Destinataires(A, ("redaction@a.fr",))],
        email,
        "https://app.exemple",
        maintenant=MAINTENANT,
    )
    alertes = TenantScope(wh, A).select("client.client_alerte")
    assert [(a["page_url"], a["priorite"], a["clics_90j"]) for a in alertes] == [
        ("https://a.fr/cdd", 1, 900),  # trié par trafic (F4)
        ("https://a.fr/essai", 2, 40),
    ]
    assert all(a["statut"] == "A_TRAITER" and a["date_effet"] == "2027-01-01" for a in alertes)
    assert all(a["email_envoye_le"] for a in alertes)
    (msg,) = email.envoyes.values()
    assert msg.destinataire == "redaction@a.fr"
    assert "2 pages à revoir" in msg.sujet
    assert (
        "https://a.fr/cdd : Article L1221-19 modifié, effet le 2027-01-01 — 900 clics" in msg.texte
    )
    assert MENTION in msg.texte and MENTION in msg.html
    assert bilan.emails == 1 and bilan.retards == []


def test_rejeu_sans_doublon_ni_second_email(tmp_path, monkeypatch):
    wh = _tranche_verticale(tmp_path, monkeypatch)
    email = FakeEmailProvider()
    dest = [Destinataires(A, ("redaction@a.fr",))]
    alertes_du_jour(wh, dest, email, "https://app", maintenant=MAINTENANT)
    bilan = alertes_du_jour(wh, dest, email, "https://app", maintenant=MAINTENANT)
    assert bilan.changements == 0 and bilan.emails == 0
    assert len(TenantScope(wh, A).select("client.client_alerte")) == 2
    assert len(email.envoyes) == 1


def test_alertes_isolees_par_tenant(tmp_path, monkeypatch):
    wh = _tranche_verticale(tmp_path, monkeypatch, tenant=A)
    email = FakeEmailProvider()
    alertes_du_jour(
        wh,
        [Destinataires(A, ("a@a.fr",)), Destinataires(B, ("b@b.fr",))],
        email,
        "https://app",
        maintenant=MAINTENANT,
    )
    assert TenantScope(wh, B).select("client.client_alerte") == []
    assert [m.destinataire for m in email.envoyes.values()] == ["a@a.fr"]


def test_sans_trafic_priorite_par_score_et_a_verifier(tmp_path, monkeypatch):
    wh = _tranche_verticale(tmp_path, monkeypatch, avec_trafic=False)
    changements = wh.select("marts.changement_article")
    lien = TenantScope(wh, A).select("client.client_page_notion", {"page_url": "https://a.fr/cdd"})[
        0
    ]
    TenantScope(wh, A).upsert(
        "client.client_page_notion",
        [{**lien, "score_rattachement": 0.4}],
        key=(
            "tenant_id",
            "page_url",
            "contenu_sha256",
            "methode",
            "article_version_id",
            "notion_id",
        ),
    )
    bilan = generer_alertes(wh, A, changements, maintenant=MAINTENANT)
    par_url = {a["page_url"]: a for a in bilan.nouvelles}
    assert par_url["https://a.fr/essai"]["priorite"] == 1  # score 1,0 devant 0,4
    assert par_url["https://a.fr/cdd"]["a_verifier"] is True
    assert par_url["https://a.fr/essai"]["a_verifier"] is False


def test_page_recrawlee_apres_le_changement_reste_alertee(tmp_path, monkeypatch):
    """Le recrawl rattache la page à la version courante quel que soit son texte : ce
    rattachement ne prouve pas que la page a été mise à jour, l'alerte est maintenue."""
    wh = _tranche_verticale(tmp_path, monkeypatch)
    (c,) = [c for c in wh.select("marts.changement_article") if c["type"] == "MODIFICATION"]
    for lien in TenantScope(wh, A).select(
        "client.client_page_notion", {"page_url": "https://a.fr/essai"}
    ):
        TenantScope(wh, A).insert_rows(
            "client.client_page_notion", [{**lien, "article_version_id": c["version_apres_id"]}]
        )
    bilan = generer_alertes(wh, A, [c], maintenant=MAINTENANT)
    assert sorted(a["page_url"] for a in bilan.nouvelles) == [
        "https://a.fr/cdd",
        "https://a.fr/essai",
    ]


def test_retard_de_detection_signale(tmp_path, monkeypatch, capsys):
    wh = _tranche_verticale(tmp_path, monkeypatch)
    plus_tard = datetime(2026, 12, 2, tzinfo=UTC)
    bilan = alertes_du_jour(
        wh, [], FakeEmailProvider(), "https://app", dry_run=True, maintenant=plus_tard
    )
    assert len(bilan.retards) == 1
    assert '"evenement": "retard_detection_48h"' in capsys.readouterr().out
    # Traité pour la première fois en retard : l'événement est quand même émis.
    bilan = alertes_du_jour(wh, [], FakeEmailProvider(), "https://app", maintenant=plus_tard)
    assert len(bilan.retards) == 1
    assert '"evenement": "retard_detection_48h"' in capsys.readouterr().out
    # Une fois traité, le changement n'est plus en retard.
    assert (
        alertes_du_jour(
            wh, [], FakeEmailProvider(), "https://app", dry_run=True, maintenant=plus_tard
        ).retards
        == []
    )


def test_synchronisation_des_statuts(tmp_path, monkeypatch):
    wh = _tranche_verticale(tmp_path, monkeypatch)
    alertes_du_jour(
        wh, [Destinataires(A, ())], FakeEmailProvider(), "https://app", maintenant=MAINTENANT
    )
    (c,) = [c for c in wh.select("marts.changement_article") if c["type"] == "MODIFICATION"]
    aid = alerte_id(A, c["changement_id"], "https://a.fr/cdd")
    n = synchroniser_statuts(
        wh,
        [
            {"tenant_id": A, "alerte_id": aid, "statut": "NON_PERTINENTE"},
            {"tenant_id": B, "alerte_id": aid, "statut": "TRAITEE"},  # autre tenant : sans effet
            {"tenant_id": A, "alerte_id": aid, "statut": "INVENTE"},
        ],
    )
    assert n == 1
    statuts = {
        a["page_url"]: a["statut"] for a in TenantScope(wh, A).select("client.client_alerte")
    }
    assert statuts == {"https://a.fr/cdd": "NON_PERTINENTE", "https://a.fr/essai": "A_TRAITER"}


@pytest.mark.parametrize("dry_run", [True])
def test_dry_run_sans_alerte_ni_email(tmp_path, monkeypatch, dry_run):
    wh = _tranche_verticale(tmp_path, monkeypatch)
    email = FakeEmailProvider()
    alertes_du_jour(
        wh,
        [Destinataires(A, ("a@a.fr",))],
        email,
        "https://app",
        dry_run=dry_run,
        maintenant=MAINTENANT,
    )
    assert "client.client_alerte" not in wh.tables and email.envoyes == {}


class BrevoQuiTombe(FakeEmailProvider):
    """Accepte le premier destinataire puis tombe en panne une fois."""

    def __init__(self):
        super().__init__()
        self.pannes = 1
        self.appels = 0

    def send(self, message):
        self.appels += 1
        if len(self.envoyes) == 1 and self.pannes:
            self.pannes -= 1
            raise RuntimeError("délai dépassé")
        return super().send(message)


def test_echec_partiel_aucun_destinataire_ne_recoit_deux_fois(tmp_path, monkeypatch):
    wh = _tranche_verticale(tmp_path, monkeypatch)
    email = BrevoQuiTombe()
    dest = [Destinataires(A, ("a@a.fr", "b@a.fr"))]
    with pytest.raises(RuntimeError):
        alertes_du_jour(wh, dest, email, "https://app", maintenant=MAINTENANT)
    alertes_du_jour(wh, dest, email, "https://app", maintenant=MAINTENANT)
    assert sorted(m.destinataire for m in email.envoyes.values()) == ["a@a.fr", "b@a.fr"]
    assert email.appels == 3  # a, b (échec), puis b seulement à la reprise
    assert all(a["email_envoye_le"] for a in TenantScope(wh, A).select("client.client_alerte"))
    assert not any("@" in r["cle"] for r in wh.select("ops.email_envoye"))


def test_trafic_search_console_rapproche_malgre_url_differente(tmp_path, monkeypatch):
    """Search Console renvoie https://www.a.fr/cdd/ ; le sitemap donne https://a.fr/cdd."""
    wh = _tranche_verticale(tmp_path, monkeypatch, avec_trafic=False)
    TenantScope(wh, A).insert_rows(
        "client.client_trafic_page",
        [
            {
                "site_id": "S1",
                "page_url": "https://www.a.fr/cdd/",
                "mois": "2026-11-01",
                "clics": 77,
                "impressions": 1,
                "recupere_le": "x",
            },
        ],
    )
    bilan = generer_alertes(wh, A, wh.select("marts.changement_article"), maintenant=MAINTENANT)
    clics = {a["page_url"]: a["clics_90j"] for a in bilan.nouvelles}
    assert clics == {"https://a.fr/cdd": 77, "https://a.fr/essai": None}
    assert bilan.nouvelles[0]["page_url"] == "https://a.fr/cdd"


def test_f5_valeur_perimee_signalee(tmp_path, monkeypatch):
    """La page mentionne encore « deux mois », valeur retirée par la réforme (F5)."""
    wh = _tranche_verticale(
        tmp_path,
        monkeypatch,
        avec_trafic=False,
        pages={
            "https://a.fr/essai": _page("Essai : deux mois maximum (art. L. 1221-19)."),
            "https://a.fr/cdd": _page("Voir L. 1221-19, sans précision de durée."),
        },
    )
    bilan = generer_alertes(wh, A, wh.select("marts.changement_article"), maintenant=MAINTENANT)
    perimees = {a["page_url"]: a["valeurs_perimees"] for a in bilan.nouvelles}
    assert perimees == {"https://a.fr/essai": ["2 mois"], "https://a.fr/cdd": []}
