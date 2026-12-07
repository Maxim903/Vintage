"""Politiques RLS : un client ne voit ni ne modifie jamais les données d'un autre."""

from __future__ import annotations

from dataclasses import dataclass

import psycopg
import pytest
from conftest import creer_utilisateur, en_tant_que

TABLES_TENANT = [
    "sites",
    "alertes_statut",
    "abonnements",
    "quotas",
    "consommation",
    "connexions_search_console",
    "membres",
]


@dataclass
class Tenant:
    id: str
    user: str
    site: str


def _creer(db: psycopg.Connection, nom: str) -> Tenant:
    uid = creer_utilisateur(db)
    en_tant_que(db, uid)
    tid = str(db.execute("select public.creer_tenant(%s)", (nom,)).fetchone()[0])
    site = str(
        db.execute(
            "insert into sites(tenant_id, url_racine, sitemap_url) values (%s, %s, %s) returning id",
            (tid, f"https://{nom}.fr", f"https://{nom}.fr/sitemap.xml"),
        ).fetchone()[0]
    )
    db.execute(
        "insert into alertes_statut(tenant_id, alerte_id, statut) values (%s, 'al-1', 'A_TRAITER')",
        (tid,),
    )
    db.execute("reset role")
    db.execute(
        "insert into abonnements(stripe_subscription_id, tenant_id, site_id, statut) "
        "values (%s, %s, %s, 'active')",
        (f"sub_{nom}", tid, site),
    )
    db.execute("insert into consommation(tenant_id, mois) values (%s, '2026-11-01')", (tid,))
    db.execute(
        "insert into connexions_search_console(tenant_id, site_id, propriete_gsc, secret_ref) "
        "values (%s, %s, %s, %s)",
        (tid, site, f"sc-domain:{nom}.fr", f"projects/p/secrets/gsc-{nom}"),
    )
    db.execute("insert into clients_stripe values (%s, %s)", (tid, f"cus_{nom}"))
    db.execute("insert into evenements_stripe(event_id, type) values (%s, 'x')", (f"evt_{nom}",))
    return Tenant(tid, uid, site)


@pytest.fixture()
def ab(db: psycopg.Connection) -> tuple[Tenant, Tenant]:
    return _creer(db, "alpha"), _creer(db, "beta")


def _compte(db: psycopg.Connection, table: str) -> int:
    return int(db.execute(f"select count(*) from {table}").fetchone()[0])  # noqa: S608


@pytest.mark.parametrize("table", TABLES_TENANT)
def test_lecture_limitee_a_son_tenant(db, ab, table):
    a, b = ab
    en_tant_que(db, a.user)
    rows = db.execute(f"select distinct tenant_id::text from {table}").fetchall()  # noqa: S608
    assert rows == [(a.id,)]
    en_tant_que(db, b.user)
    rows = db.execute(f"select distinct tenant_id::text from {table}").fetchall()  # noqa: S608
    assert rows == [(b.id,)]


def test_tenants_visibles(db, ab):
    a, _ = ab
    en_tant_que(db, a.user)
    assert db.execute("select id::text from tenants").fetchall() == [(a.id,)]


@pytest.mark.parametrize(
    "table", ["tenants", *TABLES_TENANT, "clients_stripe", "evenements_stripe"]
)
def test_anonyme_ne_voit_rien(db, ab, table):
    en_tant_que(db, None)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with db.transaction():
            db.execute(f"select * from {table}")  # noqa: S608


@pytest.mark.parametrize("table", ["clients_stripe", "evenements_stripe"])
def test_tables_serveur_invisibles_aux_utilisateurs(db, ab, table):
    a, _ = ab
    en_tant_que(db, a.user)
    assert _compte(db, table) == 0


def test_impossible_d_ecrire_chez_un_autre_tenant(db, ab):
    a, b = ab
    en_tant_que(db, a.user)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with db.transaction():
            db.execute(
                "insert into sites(tenant_id, url_racine, sitemap_url) values (%s, %s, %s)",
                (b.id, "https://pirate.fr", "https://pirate.fr/sitemap.xml"),
            )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with db.transaction():
            db.execute(
                "insert into alertes_statut(tenant_id, alerte_id, statut) values (%s, 'x', 'TRAITEE')",
                (b.id,),
            )
    # Les mises à jour et suppressions ciblant l'autre tenant n'affectent aucune ligne.
    assert (
        db.execute(
            "update alertes_statut set statut = 'TRAITEE' where tenant_id = %s", (b.id,)
        ).rowcount
        == 0
    )
    assert db.execute("delete from sites where tenant_id = %s", (b.id,)).rowcount == 0
    assert db.execute("update tenants set nom = 'x' where id = %s", (b.id,)).rowcount == 0


def test_impossible_de_deplacer_une_ligne_vers_un_autre_tenant(db, ab):
    a, b = ab
    en_tant_que(db, a.user)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with db.transaction():
            db.execute("update sites set tenant_id = %s where tenant_id = %s", (b.id, a.id))


def test_impossible_de_s_ajouter_a_un_autre_tenant(db, ab):
    a, b = ab
    en_tant_que(db, a.user)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with db.transaction():
            db.execute(
                "insert into membres(tenant_id, user_id, role) values (%s, %s, 'proprietaire')",
                (b.id, a.user),
            )


def test_facturation_et_quotas_en_lecture_seule(db, ab):
    a, _ = ab
    en_tant_que(db, a.user)
    assert db.execute("update quotas set sites_max = 999").rowcount == 0
    assert db.execute("update abonnements set statut = 'active'").rowcount == 0
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with db.transaction():
            db.execute("insert into quotas(tenant_id) values (%s)", (a.id,))


def test_statut_d_alerte_modifiable_par_son_tenant(db, ab):
    a, _ = ab
    en_tant_que(db, a.user)
    n = db.execute(
        "update alertes_statut set statut = 'TRAITEE', maj_par = %s where alerte_id = 'al-1'",
        (a.user,),
    ).rowcount
    assert n == 1


def test_statut_d_alerte_invalide_refuse(db, ab):
    a, _ = ab
    en_tant_que(db, a.user)
    with pytest.raises(psycopg.errors.CheckViolation):
        with db.transaction():
            db.execute("update alertes_statut set statut = 'FAUX'")


def test_portee_search_console_lecture_seule_imposee(db, ab):
    a, _ = ab
    db.execute("reset role")
    with pytest.raises(psycopg.errors.CheckViolation):
        with db.transaction():
            db.execute(
                "update connexions_search_console set portee = "
                "'https://www.googleapis.com/auth/webmasters' where tenant_id = %s",
                (a.id,),
            )


def test_toutes_les_tables_ont_la_rls(db):
    rows = db.execute(
        "select relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'public' and c.relkind = 'r' and not c.relrowsecurity"
    ).fetchall()
    assert rows == []


def test_destinataires_reserves_au_role_service(db, ab):
    a, _ = ab
    en_tant_que(db, a.user)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with db.transaction():
            db.execute("select * from public.destinataires_alertes()")
    db.execute("reset role")
    db.execute("set local role service_role")
    rows = db.execute("select tenant_id::text from public.destinataires_alertes()").fetchall()
    assert sorted(r[0] for r in rows) == sorted([a.id, ab[1].id])


def test_statut_du_tenant_non_modifiable_par_l_utilisateur(db, ab):
    a, _ = ab
    db.execute("reset role")
    db.execute("update tenants set statut = 'resilie', resilie_le = now() where id = %s", (a.id,))
    en_tant_que(db, a.user)
    # Le nom reste modifiable par le propriétaire…
    assert db.execute("update tenants set nom = 'Alpha SA' where id = %s", (a.id,)).rowcount == 1
    # … mais ni le statut ni la date de résiliation (sinon : réactivation sans payer).
    for colonne, valeur in (("statut", "actif"), ("resilie_le", None)):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with db.transaction():
                db.execute(
                    f"update tenants set {colonne} = %s where id = %s",  # noqa: S608
                    (valeur, a.id),
                )


def test_adresse_d_un_site_non_modifiable(db, ab):
    a, _ = ab
    en_tant_que(db, a.user)
    for colonne in ("url_racine", "sitemap_url"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with db.transaction():
                db.execute(
                    f"update sites set {colonne} = 'https://tiers.fr' where id = %s",  # noqa: S608
                    (a.site,),
                )
