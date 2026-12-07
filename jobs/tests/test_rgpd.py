from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest

from vli.rgpd import TABLES_CLIENT, TenantResilie, purger
from vli.storage import StockageLocal
from vli.warehouse import InMemoryWarehouse, TenantScope

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
MAINTENANT = datetime(2026, 12, 31, tzinfo=UTC)


@dataclass
class DepotFactice:
    resilies: list[TenantResilie]
    connexions: dict[str, list[dict[str, str | None]]] = field(default_factory=dict)
    autres_comptes: list[str | None] = field(default_factory=list)
    supprimes: list[str] = field(default_factory=list)

    def tenants_resilies(self):
        return [t for t in self.resilies if t.id not in self.supprimes]

    def connexions_du_tenant(self, tenant_id):
        return self.connexions.get(tenant_id, [])

    def comptes_google_actifs_hors(self, tenant_id):
        return self.autres_comptes

    def supprimer_tenant(self, tenant_id):
        self.supprimes.append(tenant_id)


def _donnees(tmp_path):
    wh = InMemoryWarehouse()
    st = StockageLocal(tmp_path)
    for t in (A, B):
        sc = TenantScope(wh, t)
        for table in TABLES_CLIENT:
            sc.insert_rows(table, [{"page_url": f"https://{t[:4]}.fr/x"}])
        st.ecrire(f"clients/{t}/site/abc.html", b"<html/>")
    wh.insert_rows("marts.dim_article", [{"article_id": "ART"}])
    return wh, st


def test_purge_complete_du_tenant_resilie_seulement(tmp_path):
    wh, st = _donnees(tmp_path)
    depot = DepotFactice(
        [TenantResilie(A, MAINTENANT - timedelta(days=31))],
        connexions={A: [{"id": "c1", "secret_ref": "projects/p/secrets/gsc-c1"}]},
    )
    revoques = []
    bilan = purger(
        depot,
        lambda t, tables: wh.delete_tenant(t),
        st,
        lambda c, g: revoques.append(c),
        maintenant=MAINTENANT,
    )
    assert bilan.tenants == [A] and bilan.lignes_bigquery == len(TABLES_CLIENT)
    assert bilan.objets_stockage == 1 and revoques == [
        {"id": "c1", "secret_ref": "projects/p/secrets/gsc-c1"}
    ]
    assert depot.supprimes == [A]
    for table in TABLES_CLIENT:
        assert TenantScope(wh, A).select(table) == []
        assert len(TenantScope(wh, B).select(table)) == 1  # l'autre client est intact
    assert not (tmp_path / "clients" / A).exists()
    assert (tmp_path / "clients" / B / "site" / "abc.html").exists()
    assert wh.select("marts.dim_article")  # corpus partagé conservé


def test_delai_de_grace_respecte(tmp_path):
    wh, st = _donnees(tmp_path)
    depot = DepotFactice([TenantResilie(A, MAINTENANT - timedelta(days=10))])
    assert (
        purger(
            depot, lambda t, ts: wh.delete_tenant(t), st, lambda c, g: None, maintenant=MAINTENANT
        ).tenants
        == []
    )
    assert TenantScope(wh, A).select("client.client_page")


def test_reprise_apres_echec_supabase_en_dernier(tmp_path):
    wh, st = _donnees(tmp_path)

    class DepotEnPanne(DepotFactice):
        def supprimer_tenant(self, tenant_id):
            raise RuntimeError("Supabase indisponible")

    depot = DepotEnPanne([TenantResilie(A, MAINTENANT - timedelta(days=40))])
    with pytest.raises(RuntimeError):
        purger(
            depot, lambda t, ts: wh.delete_tenant(t), st, lambda c, g: None, maintenant=MAINTENANT
        )
    # Le tenant reste « résilié » : la purge est reprise et se termine (étapes idempotentes).
    depot2 = DepotFactice(depot.resilies)
    bilan = purger(
        depot2, lambda t, ts: wh.delete_tenant(t), st, lambda c, g: None, maintenant=MAINTENANT
    )
    assert depot2.supprimes == [A] and bilan.lignes_bigquery == 0


def test_dry_run(tmp_path):
    wh, st = _donnees(tmp_path)
    depot = DepotFactice([TenantResilie(A, MAINTENANT - timedelta(days=40))])
    bilan = purger(
        depot,
        lambda t, ts: wh.delete_tenant(t),
        st,
        lambda c, g: None,
        maintenant=MAINTENANT,
        dry_run=True,
    )
    assert bilan.tenants == [A] and depot.supprimes == []
    assert TenantScope(wh, A).select("client.client_page")


def test_stockage_refuse_un_prefixe_trop_large():
    from vli.storage import StockageGcs

    s = StockageGcs.__new__(StockageGcs)
    with pytest.raises(ValueError):
        s.supprimer_prefixe("clients/")


def test_autorisation_google_partagee_avec_un_autre_client_non_revoquee(tmp_path):
    wh, st = _donnees(tmp_path)
    depot = DepotFactice(
        [TenantResilie(A, MAINTENANT - timedelta(days=31))],
        connexions={
            A: [
                {"id": "c1", "secret_ref": "projects/p/secrets/gsc-c1", "compte_google": "g1"},
                {"id": "c2", "secret_ref": "projects/p/secrets/gsc-c2", "compte_google": "g2"},
            ]
        },
        autres_comptes=["g1"],  # le compte g1 sert aussi à un autre client
    )
    appels: list[tuple[str | None, bool]] = []
    bilan = purger(
        depot,
        lambda t, tables: wh.delete_tenant(t),
        st,
        lambda c, chez_google: appels.append((c["id"], chez_google)),
        maintenant=MAINTENANT,
    )
    # Les deux secrets sont détruits ; seul g2 est révoqué chez Google.
    assert appels == [("c1", False), ("c2", True)] and bilan.jetons_revoques == 2
