import pytest

from vli.warehouse import InMemoryWarehouse, TenantIsolationError, TenantScope


def _wh() -> InMemoryWarehouse:
    wh = InMemoryWarehouse()
    TenantScope(wh, "A").insert_rows("client.client_page", [{"page_url": "https://a.fr/1"}])
    TenantScope(wh, "B").insert_rows("client.client_page", [{"page_url": "https://b.fr/1"}])
    return wh


def test_un_tenant_ne_voit_que_ses_lignes():
    wh = _wh()
    assert [r["page_url"] for r in TenantScope(wh, "A").select("client.client_page")] == [
        "https://a.fr/1"
    ]
    assert [r["page_url"] for r in TenantScope(wh, "B").select("client.client_page")] == [
        "https://b.fr/1"
    ]


def test_un_filtre_explicite_ne_peut_pas_contourner_le_tenant():
    wh = _wh()
    with pytest.raises(TenantIsolationError):
        TenantScope(wh, "A").select("client.client_page", {"tenant_id": "B"})


def test_lecture_du_dataset_client_sans_tenant_refusee():
    with pytest.raises(TenantIsolationError):
        _wh().select("client.client_page")


def test_ecriture_pour_un_autre_tenant_refusee():
    wh = _wh()
    with pytest.raises(TenantIsolationError):
        TenantScope(wh, "A").insert_rows(
            "client.client_page", [{"tenant_id": "B", "page_url": "x"}]
        )
    with pytest.raises(TenantIsolationError):
        TenantScope(wh, "A").upsert(
            "client.client_page", [{"tenant_id": "B", "page_url": "x"}], key=("page_url",)
        )


def test_upsert_ne_touche_pas_un_autre_tenant():
    wh = _wh()
    TenantScope(wh, "A").upsert(
        "client.client_page",
        [{"page_url": "https://b.fr/1", "titre": "A"}],
        key=("tenant_id", "page_url"),
    )
    assert len(TenantScope(wh, "B").select("client.client_page")) == 1


def test_tenant_vide_refuse():
    with pytest.raises(TenantIsolationError):
        TenantScope(InMemoryWarehouse(), "")


def test_suppression_rgpd_ne_supprime_que_le_tenant():
    wh = _wh()
    wh.insert_rows("marts.dim_article", [{"article_id": "LEGIARTI1"}])
    assert wh.delete_tenant("A") == 1
    assert TenantScope(wh, "A").select("client.client_page") == []
    assert len(TenantScope(wh, "B").select("client.client_page")) == 1
    assert len(wh.select("marts.dim_article")) == 1


def test_nom_de_table_invalide():
    with pytest.raises(ValueError):
        InMemoryWarehouse().select("client.page; DROP TABLE x")
