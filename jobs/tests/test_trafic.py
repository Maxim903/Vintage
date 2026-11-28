from datetime import UTC, date, datetime

import pytest

from vli.trafic.search_console import (
    TAILLE_PAGE,
    AccesPerdu,
    Connexion,
    mois_recents,
    recuperer_trafic,
)
from vli.urls import cle_url
from vli.warehouse import InMemoryWarehouse, TenantScope

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
MAINTENANT = datetime(2026, 11, 28, 4, tzinfo=UTC)


def _cx(tenant=A, cid="c1"):
    return Connexion(
        cid, tenant, f"site-{tenant[:4]}", "sc-domain:a.fr", "projects/p/secrets/gsc-x"
    )


class GscFactice:
    def __init__(self, lignes_par_mois=None, perdus=()):
        self.lignes = lignes_par_mois or {}
        self.perdus = set(perdus)
        self.appels = []

    def requete(self, c, debut, fin, depart):
        if c.id in self.perdus:
            raise AccesPerdu(c.id)
        self.appels.append((c.id, debut, fin, depart))
        toutes = self.lignes.get(debut, [])
        return toutes[depart : depart + TAILLE_PAGE]


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("https://www.a.fr/essai/", "http://a.fr/essai"),
        ("https://A.fr/essai#ancre", "https://a.fr/essai"),
        ("https://a.fr:443/", "https://a.fr"),
    ],
)
def test_cle_url_rapproche_les_variantes(a, b):
    assert cle_url(a) == cle_url(b)


def test_cle_url_distingue_les_pages():
    assert cle_url("https://a.fr/essai?p=2") != cle_url("https://a.fr/essai")
    assert cle_url("https://a.fr/essai") != cle_url("https://b.fr/essai")


def test_trois_derniers_mois():
    assert mois_recents(date(2026, 1, 15)) == [
        (date(2025, 11, 1), date(2025, 11, 30)),
        (date(2025, 12, 1), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2026, 1, 15)),
    ]


def test_recuperation_paginee_et_isolee_par_tenant():
    nov = date(2026, 11, 1)
    gros = [
        {"keys": [f"https://a.fr/p{i}"], "clicks": 1, "impressions": 2}
        for i in range(TAILLE_PAGE + 5)
    ]
    gsc = GscFactice({nov: gros})
    wh = InMemoryWarehouse()
    bilan = recuperer_trafic(wh, [_cx()], gsc, maintenant=MAINTENANT)
    assert bilan.lignes == TAILLE_PAGE + 5
    assert [a[3] for a in gsc.appels if a[1] == nov] == [0, TAILLE_PAGE]
    assert len(TenantScope(wh, A).select("client.client_trafic_page")) == TAILLE_PAGE + 5
    assert TenantScope(wh, B).select("client.client_trafic_page") == []


def test_rejeu_sans_doublon_et_mise_a_jour_du_mois_en_cours():
    nov = date(2026, 11, 1)
    wh = InMemoryWarehouse()
    recuperer_trafic(
        wh,
        [_cx()],
        GscFactice({nov: [{"keys": ["https://a.fr/x"], "clicks": 5}]}),
        maintenant=MAINTENANT,
    )
    plus_tard = datetime(2026, 11, 29, 4, tzinfo=UTC)
    recuperer_trafic(
        wh,
        [_cx()],
        GscFactice({nov: [{"keys": ["https://a.fr/x"], "clicks": 9}]}),
        maintenant=plus_tard,
    )
    (ligne,) = TenantScope(wh, A).select("client.client_trafic_page")
    assert ligne["clics"] == 9


def test_acces_revoque_par_le_client_n_arrete_pas_les_autres(capsys):
    nov = date(2026, 11, 1)
    gsc = GscFactice({nov: [{"keys": ["https://a.fr/x"], "clicks": 3}]}, perdus={"c1"})
    wh = InMemoryWarehouse()
    bilan = recuperer_trafic(wh, [_cx(A, "c1"), _cx(B, "c2")], gsc, maintenant=MAINTENANT)
    assert bilan.acces_perdus == ["c1"]
    assert len(TenantScope(wh, B).select("client.client_trafic_page")) == 1
    sortie = capsys.readouterr().out
    assert "gsc_acces_perdu" in sortie and "lot_echec" not in sortie  # pas d'alerte d'exploitation


def test_dry_run_sans_ecriture():
    gsc = GscFactice({date(2026, 11, 1): [{"keys": ["https://a.fr/x"], "clicks": 3}]})
    wh = InMemoryWarehouse()
    assert recuperer_trafic(wh, [_cx()], gsc, maintenant=MAINTENANT, dry_run=True).lignes == 1
    assert "client.client_trafic_page" not in wh.tables


def _erreur_http(code, corps):
    import io
    import urllib.error

    return urllib.error.HTTPError(
        "https://oauth2.googleapis.com/token", code, "x", {}, io.BytesIO(corps)
    )


@pytest.mark.parametrize(
    ("code", "corps", "perte_acces"),
    [
        (400, b'{"error": "invalid_grant"}', True),  # jeton révoqué par le client
        (401, b'{"error": "invalid_client"}', False),  # client OAuth mal configuré
        (400, b'{"error": "unauthorized_client"}', False),
        (500, b"panne", False),
    ],
)
def test_erreurs_oauth_distinguees(monkeypatch, code, corps, perte_acces):
    from vli.trafic import google

    monkeypatch.setattr(google, "lire_jeton", lambda *a: "jeton")

    def post(*a, **k):
        raise _erreur_http(code, corps)

    monkeypatch.setattr(google, "_post", post)
    client = google.ClientGoogleSearchConsole("id", "secret", "projects/p/cle")
    if perte_acces:
        with pytest.raises(AccesPerdu):
            client.requete(_cx(), date(2026, 11, 1), date(2026, 11, 28), 0)
    else:
        with pytest.raises(Exception) as exc:
            client.requete(_cx(), date(2026, 11, 1), date(2026, 11, 28), 0)
        assert not isinstance(exc.value, AccesPerdu)
