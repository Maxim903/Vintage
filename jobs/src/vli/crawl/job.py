"""Crawl hebdomadaire et incrémental des sites clients, puis rattachement des pages.

Pour chaque site (un lot par site et par semaine ISO, ``ops.pipeline_runs``) :
1. robots.txt (respecté, ``Crawl-delay`` compris) puis sitemap ;
2. requêtes conditionnelles, une par seconde au plus ; page inchangée (304 ou même
   empreinte de texte) : rien n'est réécrit ni re-rattaché ;
3. page modifiée : HTML brut archivé (chemin = empreinte, immuable), ``client.client_page``,
   puis rattachement (citations + LLM) dans ``client.client_page_notion``.
Toutes les écritures passent par ``TenantScope`` : aucune ligne sans ``tenant_id``.
"""

from __future__ import annotations

import hashlib
import urllib.parse
from dataclasses import dataclass, field

from vli.corpus.valeurs import valeurs_chiffrees
from vli.costs import PaidCallGuard
from vli.crawl.extraction import extraire
from vli.crawl.http import Recuperateur, RecuperateurHttp
from vli.crawl.sitemap import charger_robots, urls_du_site
from vli.journal import journaliser
from vli.ops import LotDejaTraite, pipeline_run, utcnow
from vli.providers.base import PaidProvider
from vli.rattachement.pages import Referentiel, rattacher_page
from vli.sites import Site
from vli.storage import StockageBrut
from vli.warehouse import Row, TenantScope, Warehouse

JOB = "crawl"


@dataclass
class BilanCrawl:
    site_id: str
    urls: int = 0
    inchangees: int = 0
    modifiees: int = 0
    erreurs: int = 0
    rattachements: int = 0
    citations_hors_corpus: set[str] = field(default_factory=set)
    deja_traite: bool = False


def lot_du_site(site: Site) -> str:
    annee, semaine, _ = utcnow().isocalendar()
    return f"{site.id}:{annee}-S{semaine:02d}"


def _dernieres_pages(scope: TenantScope, site_id: str) -> dict[str, Row]:
    pages: dict[str, Row] = {}
    for r in scope.select("client.client_page", {"site_id": site_id}):
        if r["page_url"] not in pages or str(r["vue_le"]) > str(pages[r["page_url"]]["vue_le"]):
            pages[r["page_url"]] = r
    return pages


def crawler_site(
    wh: Warehouse,
    stockage: StockageBrut,
    site: Site,
    ref: Referentiel,
    *,
    recup: Recuperateur | None = None,
    guard: PaidCallGuard | None = None,
    provider: PaidProvider | None = None,
    dry_run: bool = False,
) -> BilanCrawl:
    bilan = BilanCrawl(site_id=site.id)
    recup = recup or RecuperateurHttp()
    scope = TenantScope(wh, site.tenant_id)
    try:
        with pipeline_run(wh, JOB, lot_du_site(site), dry_run=dry_run) as ctx:
            robots = charger_robots(recup, site.url_racine)
            hote = urllib.parse.urlsplit(site.url_racine).hostname or ""
            if isinstance(recup, RecuperateurHttp) and robots.delai():
                recup.delais_robots[hote] = robots.delai() or 0.0
            urls = urls_du_site(recup, robots, site.url_racine, site.sitemap_url, site.pages_max)
            bilan.urls = len(urls)
            connues = _dernieres_pages(scope, site.id)

            for url in urls:
                avant = connues.get(url, {})
                # Page lue avant l'ajout des valeurs chiffrées (F5) : relecture complète, sans
                # requête conditionnelle, pour compléter ses valeurs.
                a_completer = bool(avant) and avant.get("valeurs") is None
                rep = recup.get(
                    url,
                    etag=None if a_completer else avant.get("etag"),
                    last_modified=None if a_completer else avant.get("last_modified"),
                )
                if rep.non_modifie:
                    bilan.inchangees += 1
                    continue
                maintenant = utcnow().isoformat()
                if rep.statut != 200 or "html" not in (rep.type_contenu or "text/html"):
                    bilan.erreurs += 1
                    if not dry_run and avant.get("statut_http") != rep.statut:
                        scope.upsert(
                            "client.client_page",
                            [
                                {
                                    **avant,
                                    "site_id": site.id,
                                    "page_url": url,
                                    "statut_http": rep.statut,
                                    "vue_le": maintenant,
                                }
                            ],
                            key=("tenant_id", "site_id", "page_url"),
                        )
                    continue
                page = extraire(rep.contenu)
                # Empreinte du titre ET du texte : un titre modifié relance le rattachement.
                sha = hashlib.sha256(f"{page.titre or ''}\n{page.texte}".encode()).hexdigest()
                if sha == avant.get("contenu_sha256"):
                    bilan.inchangees += 1
                    if a_completer and not dry_run:
                        # Contenu identique : pas de nouveau rattachement (ni d'appel payant),
                        # seulement les valeurs chiffrées.
                        scope.upsert(
                            "client.client_page",
                            [{**avant, "valeurs": valeurs_chiffrees(page.texte)}],
                            key=("tenant_id", "site_id", "page_url"),
                        )
                    continue
                bilan.modifiees += 1
                res = rattacher_page(
                    ref,
                    site_id=site.id,
                    page_url=url,
                    titre=page.titre,
                    texte=page.texte,
                    contenu_sha256=sha,
                    maintenant=maintenant,
                    guard=guard,
                    provider=provider,
                    tenant_id=site.tenant_id,
                )
                bilan.citations_hors_corpus.update(res.citations_hors_corpus)
                bilan.rattachements += len(res.lignes)
                if dry_run:
                    continue
                chemin = stockage.ecrire(
                    f"clients/{site.tenant_id}/{site.id}/{sha}.html", rep.contenu
                )
                # Rattachements d'abord, page ensuite : si le lot échoue entre les deux, la
                # page garde son ancienne empreinte et sera retraitée à la reprise.
                if res.lignes:
                    scope.upsert(
                        "client.client_page_notion",
                        res.lignes,
                        key=(
                            "tenant_id",
                            "page_url",
                            "contenu_sha256",
                            "methode",
                            "article_version_id",
                            "notion_id",
                        ),
                    )
                scope.upsert(
                    "client.client_page",
                    [
                        {
                            "site_id": site.id,
                            "page_url": url,
                            "titre": page.titre,
                            "contenu_sha256": sha,
                            "valeurs": valeurs_chiffrees(page.texte),
                            "etag": rep.etag,
                            "last_modified": rep.last_modified,
                            "statut_http": rep.statut,
                            "chemin_gcs": chemin,
                            "vue_le": maintenant,
                        }
                    ],
                    key=("tenant_id", "site_id", "page_url"),
                )
            ctx.nb_lignes = bilan.modifiees
    except LotDejaTraite:
        bilan.deja_traite = True
        return bilan
    journaliser(
        "crawl_site",
        site_id=site.id,
        urls=bilan.urls,
        modifiees=bilan.modifiees,
        inchangees=bilan.inchangees,
        erreurs=bilan.erreurs,
        rattachements=bilan.rattachements,
        dry_run=dry_run,
    )
    return bilan
