"""Facturation : idempotence et ordre des webhooks Stripe, quotas, droits."""

from __future__ import annotations

import psycopg
import pytest
from conftest import en_tant_que
from test_rls import Tenant, _creer

ABO = (
    "select public.stripe_appliquer_abonnement(%s, %s, %s, %s, 'price_veille', 1, now(), false, %s)"
)


def _service(db: psycopg.Connection) -> None:
    db.execute("reset role")
    db.execute("set local role service_role")


@pytest.fixture()
def t(db: psycopg.Connection) -> Tenant:
    return _creer(db, "alpha")


def _statut(db, sub):
    db.execute("reset role")
    return db.execute(
        "select statut from abonnements where stripe_subscription_id = %s", (sub,)
    ).fetchone()[0]


def test_evenement_rejoue_traite_une_seule_fois(db, t):
    _service(db)
    assert db.execute("select public.stripe_recevoir_evenement('evt_1', 'x')").fetchone()[0]
    db.execute("select public.stripe_marquer_traite('evt_1')")
    assert not db.execute("select public.stripe_recevoir_evenement('evt_1', 'x')").fetchone()[0]


def test_evenement_non_termine_est_rejouable(db, t):
    _service(db)
    db.execute("select public.stripe_recevoir_evenement('evt_2', 'x')")
    # Traitement interrompu (pas de marquage) : la redelivery doit être traitée.
    assert db.execute("select public.stripe_recevoir_evenement('evt_2', 'x')").fetchone()[0]


def test_evenements_dans_le_desordre(db, t):
    _service(db)
    assert db.execute(ABO, ("sub_a", t.id, t.site, "active", 200)).fetchone()[0]
    # Un événement plus ancien arrive après coup : ignoré.
    assert not db.execute(ABO, ("sub_a", t.id, t.site, "incomplete", 100)).fetchone()[0]
    assert _statut(db, "sub_a") == "active"
    _service(db)
    # Rejeu exact du même événement : sans effet de bord.
    db.execute(ABO, ("sub_a", t.id, t.site, "active", 200))
    assert _statut(db, "sub_a") == "active"


def test_resiliation_puis_reabonnement(db, t):
    db.execute("reset role")
    db.execute("delete from abonnements where tenant_id = %s", (t.id,))
    _service(db)
    db.execute(ABO, ("sub_b", t.id, t.site, "active", 100))
    db.execute(ABO, ("sub_b", t.id, t.site, "canceled", 200))
    db.execute("reset role")
    assert (
        db.execute("select statut from tenants where id = %s", (t.id,)).fetchone()[0] == "resilie"
    )
    _service(db)
    db.execute(ABO, ("sub_c", t.id, t.site, "active", 300))
    db.execute("reset role")
    assert db.execute("select statut from tenants where id = %s", (t.id,)).fetchone()[0] == "actif"


def test_abonnement_ne_peut_pas_viser_le_site_d_un_autre_tenant(db, t):
    b = _creer(db, "beta")
    _service(db)
    with pytest.raises(psycopg.errors.RaiseException):
        with db.transaction():
            db.execute(ABO, ("sub_x", t.id, b.site, "active", 1))


def test_abonnement_ne_change_jamais_de_tenant(db, t):
    b = _creer(db, "beta")
    _service(db)
    db.execute(ABO, ("sub_y", t.id, t.site, "active", 1))
    assert not db.execute(ABO, ("sub_y", b.id, None, "canceled", 2)).fetchone()[0]
    db.execute("reset role")
    row = db.execute(
        "select tenant_id::text, statut from abonnements where stripe_subscription_id = 'sub_y'"
    ).fetchone()
    assert row == (t.id, "active")


@pytest.mark.parametrize(
    "appel",
    [
        "select public.stripe_recevoir_evenement('e', 'x')",
        "select public.stripe_marquer_traite('e')",
        "select public.stripe_lier_client(gen_random_uuid(), 'cus')",
        "select public.stripe_appliquer_abonnement('s', gen_random_uuid(), null, 'active', 'p', 1, now(), false, 1)",
    ],
)
def test_fonctions_stripe_interdites_aux_utilisateurs(db, t, appel):
    en_tant_que(db, t.user)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with db.transaction():
            db.execute(appel)


def test_quota_de_sites(db, t):
    en_tant_que(db, t.user)
    # 1 abonnement actif (fixture) : 1 site abonné + 1 site en attente d'abonnement.
    assert db.execute("select public.sites_autorises(%s)", (t.id,)).fetchone()[0] == 2
    db.execute(
        "insert into sites(tenant_id, url_racine, sitemap_url) values (%s, %s, %s)",
        (t.id, "https://deux.fr", "https://deux.fr/sitemap.xml"),
    )
    # Un troisième site sans nouvel abonnement : refusé.
    with pytest.raises(psycopg.errors.CheckViolation):
        with db.transaction():
            db.execute(
                "insert into sites(tenant_id, url_racine, sitemap_url) values (%s, %s, %s)",
                (t.id, "https://trois.fr", "https://trois.fr/sitemap.xml"),
            )
    # Le deuxième site s'abonne : un nouveau site peut être ajouté.
    _service(db)
    db.execute(ABO, ("sub_2", t.id, None, "active", 1))
    en_tant_que(db, t.user)
    db.execute(
        "insert into sites(tenant_id, url_racine, sitemap_url) values (%s, %s, %s)",
        (t.id, "https://trois.fr", "https://trois.fr/sitemap.xml"),
    )


def test_ajouts_simultanes_serialises(db_url, db, t):
    """Deux transactions concurrentes ne peuvent pas dépasser le quota ensemble."""
    import threading

    db.commit()
    resultats: list[str] = []

    def ajouter(url: str, pret: threading.Barrier) -> None:
        with psycopg.connect(db_url) as c:
            en_tant_que(c, t.user)
            pret.wait()
            try:
                c.execute(
                    "insert into sites(tenant_id, url_racine, sitemap_url) values (%s, %s, %s)",
                    (t.id, url, url + "/sitemap.xml"),
                )
                c.commit()
                resultats.append("ok")
            except psycopg.errors.CheckViolation:
                resultats.append("refus")

    pret = threading.Barrier(2)
    fils = [
        threading.Thread(target=ajouter, args=(u, pret)) for u in ("https://x1.fr", "https://x2.fr")
    ]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    # Quota : 2 (1 abonnement + 1 en attente), 1 site existant -> un seul ajout possible.
    assert sorted(resultats) == ["ok", "refus"]


def test_quota_d_un_autre_tenant_illisible(db, t):
    b = _creer(db, "beta")
    en_tant_que(db, t.user)
    assert db.execute("select public.sites_autorises(%s)", (b.id,)).fetchone()[0] is None


def test_abonnement_d_un_site_supprime_reste_applicable(db, t):
    _service(db)
    db.execute(ABO, ("sub_z", t.id, t.site, "active", 1))
    db.execute("reset role")
    db.execute("delete from sites where id = %s", (t.site,))
    _service(db)
    # La résiliation d'un abonnement dont le site a été supprimé est enregistrée.
    assert db.execute(ABO, ("sub_z", t.id, t.site, "canceled", 2)).fetchone()[0]
    assert _statut(db, "sub_z") == "canceled"
