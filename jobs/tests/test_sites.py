from vli.sites import DepotSitesSupabase


def test_entetes_selon_le_format_de_cle():
    nouvelle = DepotSitesSupabase("https://x.supabase.co", "sb_secret_abc")._entetes()
    assert nouvelle == {"apikey": "sb_secret_abc"}
    ancienne = DepotSitesSupabase("https://x.supabase.co", "eyJhbGciOi.jeton.signe")._entetes()
    assert ancienne["Authorization"] == "Bearer eyJhbGciOi.jeton.signe"


def test_valeur_provisoire_traitee_comme_absente(monkeypatch):
    import pytest

    from vli.config import ConfigurationManquante

    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "a-renseigner")
    with pytest.raises(ConfigurationManquante, match="SUPABASE_SERVICE_ROLE_KEY"):
        DepotSitesSupabase.depuis_env()


def test_lecture_paginee_au_dela_du_plafond_supabase():
    """Supabase plafonne chaque réponse : toutes les pages doivent être lues."""
    import urllib.parse

    lignes = [
        {"tenant_id": f"t{i:05d}", "alerte_id": "a", "statut": "TRAITEE"} for i in range(2500)
    ]
    plafond = 700  # max_rows du serveur, inférieur à la taille de page demandée
    demandes = []

    def page(chemin: str) -> list[dict[str, object]]:
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(chemin).query)
        demandes.append(q)
        debut = int(q["offset"][0])
        return lignes[debut : debut + min(int(q["limit"][0]), plafond)]

    depot = DepotSitesSupabase("https://x.supabase.co", "sb_secret_abc")
    depot._get_page = page  # type: ignore[method-assign]
    assert depot.statuts_alertes() == lignes
    assert all(q["order"] == ["tenant_id,alerte_id"] for q in demandes)
