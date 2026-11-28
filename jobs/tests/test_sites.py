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
