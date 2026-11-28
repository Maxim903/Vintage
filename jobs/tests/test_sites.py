from vli.sites import DepotSitesSupabase


def test_entetes_selon_le_format_de_cle():
    nouvelle = DepotSitesSupabase("https://x.supabase.co", "sb_secret_abc")._entetes()
    assert nouvelle == {"apikey": "sb_secret_abc"}
    ancienne = DepotSitesSupabase("https://x.supabase.co", "eyJhbGciOi.jeton.signe")._entetes()
    assert ancienne["Authorization"] == "Bearer eyJhbGciOi.jeton.signe"
