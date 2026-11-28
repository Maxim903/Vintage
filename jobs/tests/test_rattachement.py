import gzip
import json
from dataclasses import dataclass, field

import pytest

from vli.costs import Budget, PaidCallGuard
from vli.crawl import job as job_crawl
from vli.crawl.extraction import extraire
from vli.crawl.http import Cadenceur, Reponse
from vli.crawl.sitemap import Robots, charger_robots, urls_du_site
from vli.providers.fake import FakeLlmProvider
from vli.rattachement.citations import extraire_citations
from vli.rattachement.notions import extraire_notions, notion_id
from vli.rattachement.pages import charger_referentiel
from vli.sites import Site
from vli.storage import StockageLocal
from vli.warehouse import InMemoryWarehouse, TenantScope

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"


# --- Citations ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("La période d'essai (article L. 1221-19 du Code du travail).", [("L1221-19", 1.0)]),
        (
            "Voir art. L.1221-19, L. 1221-20 et L1221-21.",
            [("L1221-19", 0.9), ("L1221-20", 0.9), ("L1221-21", 0.9)],
        ),
        (
            "Les articles L. 1234-1 à L. 1234-3 et R. 1234-1-2.",
            [("L1234-1", 0.9), ("L1234-3", 0.9), ("R1234-1-2", 0.9)],
        ),
        ("Selon l'article L. 1110-4 du code de la santé publique.", []),
        (
            "L. 1110-4 et L. 1111-2 du code de la santé publique. Puis L. 1132-1 s'applique.",
            [("L1132-1", 0.9)],
        ),
        ("Le décret (R* 1234-5) et D 1234-6.", [("R1234-5", 0.9), ("D1234-6", 0.9)]),
        ("Code postal 75001 ; tél. 01 23 45 67 89 ; ISBN 1234-5678.", []),
        ("art. L. 3121-27 C. trav.", [("L3121-27", 1.0)]),
    ],
)
def test_citations(texte, attendu):
    assert [(c.num, c.confiance) for c in extraire_citations(texte)] == attendu


# --- Extraction HTML ------------------------------------------------------------------


def test_extraction_ignore_navigation_et_scripts():
    html = (
        b"<html><head><title>P&eacute;riode d'essai</title><script>var x='L. 1234-5'</script>"
        b"</head><body><nav>Menu L. 9999-9</nav><article><h1>Essai</h1><p>Article L. 1221-19."
        b"</p></article><footer>Mentions</footer></body></html>"
    )
    page = extraire(html)
    assert page.titre == "Période d'essai"
    assert page.texte == "Essai\nArticle L. 1221-19."


# --- Cadence --------------------------------------------------------------------------


def test_au_plus_une_requete_par_seconde_et_crawl_delay():
    t = [0.0]
    pauses = []

    def dormir(s):
        pauses.append(s)
        t[0] += s

    c = Cadenceur(horloge=lambda: t[0], dormir=dormir)
    for _ in range(3):
        c.attendre("exemple.fr")
        t[0] += 0.2  # le traitement prend 0,2 s
    c.attendre("exemple.fr", intervalle_s=5.0)  # Crawl-delay plus long
    c.attendre("autre.fr")  # autre hôte : pas d'attente
    assert pauses == pytest.approx([0.8, 0.8, 4.8])


# --- Site factice ---------------------------------------------------------------------


def _sitemap(urls):
    corps = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
    return (
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{corps}</urlset>"
    ).encode()


@dataclass
class SiteFactice:
    pages: dict[str, bytes]
    robots: str = "User-agent: *\nDisallow: /prive/\n"
    etags: dict[str, str] = field(default_factory=dict)
    requetes: list[str] = field(default_factory=list)

    def get(self, url, *, etag=None, last_modified=None):
        self.requetes.append(url)
        if url.endswith("/robots.txt"):
            return Reponse(url, 200, self.robots.encode())
        if url.endswith("/sitemap_index.xml"):
            idx = (
                '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                "<sitemap><loc>https://a.fr/sitemap-1.xml.gz</loc></sitemap>"
                "<sitemap><loc>https://autre.fr/sitemap.xml</loc></sitemap></sitemapindex>"
            )
            return Reponse(url, 200, idx.encode())
        if url.endswith("/sitemap-1.xml.gz"):
            urls = [*self.pages, "https://a.fr/prive/x", "https://ailleurs.fr/p"]
            return Reponse(url, 200, gzip.compress(_sitemap(urls)))
        if url not in self.pages:
            return Reponse(url, 404, b"")
        e = self.etags.get(url)
        if e and etag == e:
            return Reponse(url, 304, b"")
        return Reponse(url, 200, self.pages[url], etag=e, type_contenu="text/html; charset=utf-8")


def _page(texte):
    corps = f"<main><p>{texte}</p></main>"
    return f"<html><head><title>T</title></head><body>{corps}</body></html>".encode()


def test_robots_et_sitemaps():
    s = SiteFactice({"https://a.fr/essai": _page("x")})
    robots = charger_robots(s, "https://a.fr")
    urls = urls_du_site(s, robots, "https://a.fr", "https://a.fr/sitemap_index.xml", 100)
    assert urls == ["https://a.fr/essai"]  # /prive/ interdit, autres sites écartés
    assert "https://autre.fr/sitemap.xml" not in s.requetes
    assert not Robots.depuis_texte("User-agent: VintageLegalBot\nDisallow: /").autorise(
        "https://a.fr/x"
    )


def test_robots_inaccessible_interdit_tout():
    class Panne:
        def get(self, url, **_):
            return Reponse(url, 503, b"")

    assert not charger_robots(Panne(), "https://a.fr").autorise("https://a.fr/x")


# --- Corpus et notions ----------------------------------------------------------------


def _corpus(wh):
    wh.insert_rows(
        "marts.dim_article",
        [
            {"article_id": "ART1", "num": "L1221-19", "version_courante_id": "V1"},
            {"article_id": "ART2", "num": "L1234-1", "version_courante_id": "V2"},
        ],
    )
    wh.insert_rows(
        "marts.dim_article_version",
        [
            {
                "version_id": "V1",
                "article_id": "ART1",
                "num": "L1221-19",
                "etat": "VIGUEUR",
                "texte": "La période d'essai a une durée maximale de deux mois.",
            },
            {
                "version_id": "V2",
                "article_id": "ART2",
                "num": "L1234-1",
                "etat": "VIGUEUR",
                "texte": "Le salarié licencié a droit à un préavis.",
            },
        ],
    )


def _llm_notions(req):
    if "L1221-19" in req.payload["utilisateur"]:
        return json.dumps(
            {
                "notions": [{"libelle": "Période d'essai", "situation_de_vie": "être embauché"}],
                "confiance": 0.95,
            }
        )
    return json.dumps({"notions": [{"libelle": "préavis de licenciement"}], "confiance": 0.5})


def _guard(wh, dry_run=False):
    return PaidCallGuard(wh, Budget(plafond_lot_eur=10), "lot", dry_run)


def test_extraction_des_notions_incrementale():
    wh = InMemoryWarehouse()
    _corpus(wh)
    llm = FakeLlmProvider(_llm_notions)
    bilan = extraire_notions(wh, _guard(wh), llm)
    assert bilan.articles_traites == 2 and llm.appels == 2
    statuts = {
        e["notion_libelle"]: e["statut_validation"] for e in wh.select("marts.fait_extraction")
    }
    assert statuts == {"période d'essai": "AUTO", "préavis de licenciement": "A_REVOIR"}
    assert len(wh.select("marts.ref_modele_prompt")) == 1
    # Second passage : rien à refaire, rien à repayer.
    assert extraire_notions(wh, _guard(wh), llm).articles_a_traiter == 0
    assert llm.appels == 2


def test_extraction_des_notions_en_dry_run():
    wh = InMemoryWarehouse()
    _corpus(wh)
    llm = FakeLlmProvider(_llm_notions)
    guard = _guard(wh, dry_run=True)
    bilan = extraire_notions(wh, guard, llm)
    assert llm.appels == 0 and guard.rapport.nb_appels == 2 and bilan.articles_traites == 0
    assert wh.select("marts.fait_extraction") == []


def test_sortie_invalide_mise_en_revue():
    wh = InMemoryWarehouse()
    _corpus(wh)
    bilan = extraire_notions(wh, _guard(wh), FakeLlmProvider(lambda r: "{}"))
    assert bilan.en_revue == 2 and wh.select("marts.fait_extraction") == []


# --- Crawl et rattachement ------------------------------------------------------------


def _site(tenant, sid="S1"):
    return Site(sid, tenant, "https://a.fr", "https://a.fr/sitemap_index.xml", pages_max=100)


def _crawler(wh, tmp_path, site, recup, semaine, monkeypatch, **kw):
    monkeypatch.setattr(job_crawl, "lot_du_site", lambda s: f"{s.id}:{semaine}")
    ref = charger_referentiel(wh)
    return job_crawl.crawler_site(wh, StockageLocal(tmp_path), site, ref, recup=recup, **kw)


def test_crawl_incremental_et_rattachement_par_citation(tmp_path, monkeypatch):
    wh = InMemoryWarehouse()
    _corpus(wh)
    site = SiteFactice(
        {
            "https://a.fr/essai": _page(
                "La période d'essai (article L. 1221-19 du code du travail)."
            ),
            "https://a.fr/vieux": _page("Voir l'ancien article L. 122-4 et L. 1999-1."),
        },
        etags={"https://a.fr/essai": '"v1"'},
    )
    b1 = _crawler(wh, tmp_path, _site(A), site, "S1", monkeypatch)
    assert (b1.urls, b1.modifiees, b1.rattachements) == (2, 2, 1)
    assert b1.citations_hors_corpus == {"L1999-1"}  # inconnu du corpus (F5)
    liens = TenantScope(wh, A).select("client.client_page_notion")
    assert [(r["article_version_id"], r["methode"], r["score_rattachement"]) for r in liens] == [
        ("V1", "CITATION_EXPLICITE", 1.0)
    ]
    assert len(list(tmp_path.rglob("*.html"))) == 2

    # Semaine suivante : /essai répond 304, /vieux est identique -> aucune réécriture.
    b2 = _crawler(wh, tmp_path, _site(A), site, "S2", monkeypatch)
    assert (b2.modifiees, b2.inchangees) == (0, 2)
    assert len(TenantScope(wh, A).select("client.client_page")) == 2

    # La page change : nouvelle empreinte, nouveaux rattachements.
    site.pages["https://a.fr/vieux"] = _page("Préavis : article L. 1234-1.")
    b3 = _crawler(wh, tmp_path, _site(A), site, "S3", monkeypatch)
    assert b3.modifiees == 1
    page = TenantScope(wh, A).select("client.client_page", {"page_url": "https://a.fr/vieux"})
    liens = TenantScope(wh, A).select(
        "client.client_page_notion", {"contenu_sha256": page[0]["contenu_sha256"]}
    )
    assert [r["article_version_id"] for r in liens] == ["V2"]


def test_crawl_isole_par_tenant(tmp_path, monkeypatch):
    wh = InMemoryWarehouse()
    _corpus(wh)
    site = SiteFactice({"https://a.fr/essai": _page("article L. 1221-19")})
    _crawler(wh, tmp_path, _site(A, "SA"), site, "S1", monkeypatch)
    assert TenantScope(wh, B).select("client.client_page") == []
    assert TenantScope(wh, B).select("client.client_page_notion") == []
    assert {r["tenant_id"] for r in wh.tables["client.client_page"]} == {A}


def test_crawl_dry_run_n_ecrit_rien(tmp_path, monkeypatch):
    wh = InMemoryWarehouse()
    _corpus(wh)
    site = SiteFactice({"https://a.fr/essai": _page("article L. 1221-19")})
    b = _crawler(wh, tmp_path, _site(A), site, "S1", monkeypatch, dry_run=True)
    assert b.modifiees == 1
    assert "client.client_page" not in wh.tables
    assert not list(tmp_path.rglob("*.html"))


def test_rattachement_llm_limite_aux_notions_connues(tmp_path, monkeypatch):
    wh = InMemoryWarehouse()
    _corpus(wh)
    extraire_notions(wh, _guard(wh), FakeLlmProvider(_llm_notions))
    essai = notion_id("Période d'essai")

    def repondre(req):
        assert essai in req.payload["utilisateur"]  # les candidats sont fournis au modèle
        return json.dumps(
            {
                "rattachements": [
                    {
                        "notion_id": essai,
                        "confiance": 0.6,
                        "justification": "Page consacrée à l'essai.",
                    },
                    {"notion_id": "N-invente", "confiance": 0.99, "justification": "inventé"},
                ],
                "confiance": 0.6,
            }
        )

    llm = FakeLlmProvider(repondre)
    site = SiteFactice({"https://a.fr/essai": _page("Combien de temps dure l'essai d'un CDI ?")})
    _crawler(wh, tmp_path, _site(A), site, "S1", monkeypatch, guard=_guard(wh), provider=llm)
    liens = TenantScope(wh, A).select("client.client_page_notion")
    assert [(r["notion_id"], r["article_version_id"], r["methode"]) for r in liens] == [
        (essai, "V1", "LLM")
    ]
    assert liens[0]["score_rattachement"] == 0.6 and liens[0]["version_prompt"] == "v1"


# --- Corrections de revue : SSRF, bombe gzip, sitemap indisponible, titre ------------


@pytest.mark.parametrize(
    ("url", "adresses", "autorise"),
    [
        ("https://editeur.fr/page", ["93.184.216.34"], True),
        ("http://localhost/admin", ["127.0.0.1"], False),
        ("https://interne.fr/", ["10.1.2.3"], False),
        ("http://metadonnees/", ["169.254.169.254"], False),
        ("https://v6.fr/", ["::1"], False),
        ("https://mixte.fr/", ["93.184.216.34", "192.168.1.1"], False),
        ("https://editeur.fr:8080/", ["93.184.216.34"], False),
        ("ftp://editeur.fr/", ["93.184.216.34"], False),
        ("https://inconnu.invalid/", [], False),
    ],
)
def test_destinations_non_publiques_refusees(url, adresses, autorise):
    from vli.crawl.http import DestinationInterdite, verifier_destination

    if autorise:
        verifier_destination(url, resoudre=lambda h: adresses)
    else:
        with pytest.raises(DestinationInterdite):
            verifier_destination(url, resoudre=lambda h: adresses)


def test_alias_www_considere_comme_le_meme_site():
    from vli.crawl.http import hote_canonique
    from vli.crawl.sitemap import meme_site

    assert hote_canonique("WWW.Exemple.fr.") == hote_canonique("exemple.fr")
    assert meme_site("https://www.a.fr/x", "https://a.fr")
    assert not meme_site("https://a.fr.pirate.com/x", "https://a.fr")


def test_bombe_gzip_refusee():
    from vli.crawl.sitemap import SitemapInvalide, lire_sitemap

    bombe = gzip.compress(b" " * (60 * 1024 * 1024))
    assert len(bombe) < 5 * 1024 * 1024
    with pytest.raises(SitemapInvalide):
        lire_sitemap(bombe)


def test_sitemap_indisponible_le_lot_echoue_et_sera_repris(tmp_path, monkeypatch):
    wh = InMemoryWarehouse()
    _corpus(wh)

    class SitemapEnPanne(SiteFactice):
        panne = True

        def get(self, url, **kw):
            if self.panne and "sitemap" in url:
                return Reponse(url, 503, b"")
            return super().get(url, **kw)

    site = SitemapEnPanne({"https://a.fr/essai": _page("article L. 1221-19")})
    with pytest.raises(Exception, match="HTTP 503"):
        _crawler(wh, tmp_path, _site(A), site, "S1", monkeypatch)
    site.panne = False
    b = _crawler(wh, tmp_path, _site(A), site, "S1", monkeypatch)  # même semaine : repris
    assert b.modifiees == 1
    assert [r["statut"] for r in wh.select("ops.pipeline_runs")] == ["ECHEC", "SUCCES"]


def test_titre_modifie_relance_le_rattachement(tmp_path, monkeypatch):
    wh = InMemoryWarehouse()
    _corpus(wh)
    site = SiteFactice({"https://a.fr/essai": _page("article L. 1221-19")})
    _crawler(wh, tmp_path, _site(A), site, "S1", monkeypatch)
    site.pages["https://a.fr/essai"] = site.pages["https://a.fr/essai"].replace(
        b"<title>T</title>", b"<title>Nouveau titre</title>"
    )
    b = _crawler(wh, tmp_path, _site(A), site, "S2", monkeypatch)
    assert b.modifiees == 1
    (page,) = TenantScope(wh, A).select("client.client_page")
    assert page["titre"] == "Nouveau titre"


def test_pages_anciennes_completees_avec_leurs_valeurs(tmp_path, monkeypatch):
    """Page lue avant F5 (sans « valeurs ») : relue sans requête conditionnelle, complétée."""
    wh = InMemoryWarehouse()
    _corpus(wh)
    site = SiteFactice(
        {"https://a.fr/essai": _page("Essai de deux mois (L. 1221-19).")},
        etags={"https://a.fr/essai": '"v1"'},
    )
    _crawler(wh, tmp_path, _site(A), site, "S1", monkeypatch)
    (page,) = TenantScope(wh, A).select("client.client_page")
    TenantScope(wh, A).upsert(
        "client.client_page", [{**page, "valeurs": None}], key=("tenant_id", "site_id", "page_url")
    )
    nb_liens = len(TenantScope(wh, A).select("client.client_page_notion"))
    b = _crawler(wh, tmp_path, _site(A), site, "S2", monkeypatch)
    assert b.modifiees == 0  # contenu identique : pas de nouveau rattachement
    (page,) = TenantScope(wh, A).select("client.client_page")
    assert page["valeurs"] == ["2 mois"]
    assert len(TenantScope(wh, A).select("client.client_page_notion")) == nb_liens
