"""Lecture de robots.txt et des sitemaps (index et sitemaps simples, éventuellement gzippés)."""

from __future__ import annotations

import urllib.parse
import urllib.robotparser
import zlib
from dataclasses import dataclass

from defusedxml.ElementTree import fromstring as xml_sur

from vli.crawl.http import JETON_ROBOTS, Recuperateur, hote_canonique

NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
MAX_SITEMAPS = 50


@dataclass
class Robots:
    analyseur: urllib.robotparser.RobotFileParser

    @classmethod
    def depuis_texte(cls, texte: str) -> Robots:
        a = urllib.robotparser.RobotFileParser()
        a.parse(texte.splitlines())
        return cls(a)

    def autorise(self, url: str) -> bool:
        return self.analyseur.can_fetch(JETON_ROBOTS, url)

    def delai(self) -> float | None:
        d = self.analyseur.crawl_delay(JETON_ROBOTS)
        return float(d) if d is not None else None


def charger_robots(recup: Recuperateur, url_racine: str) -> Robots:
    """robots.txt absent (404) : tout est permis ; inaccessible (5xx) : rien n'est permis."""
    url = urllib.parse.urljoin(url_racine, "/robots.txt")
    r = recup.get(url)
    if r.statut == 200:
        return Robots.depuis_texte(r.contenu.decode("utf-8", errors="replace"))
    if 400 <= r.statut < 500:
        return Robots.depuis_texte("")
    return Robots.depuis_texte("User-agent: *\nDisallow: /")


TAILLE_MAX_DECOMPRESSEE = 50 * 1024 * 1024  # la norme sitemaps fixe 50 Mo non compressés


class SitemapInvalide(ValueError):
    pass


class SitemapIndisponible(RuntimeError):
    """Un sitemap n'a pas pu être lu : le lot échoue pour être repris (pas de crawl partiel)."""


def _decompresser(contenu: bytes) -> bytes:
    """Décompression bornée : une « bombe » gzip ne peut pas épuiser la mémoire du job."""
    if contenu[:2] != b"\x1f\x8b":
        return contenu
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    sortie = d.decompress(contenu, TAILLE_MAX_DECOMPRESSEE + 1)
    if len(sortie) > TAILLE_MAX_DECOMPRESSEE or d.unconsumed_tail:
        raise SitemapInvalide("Sitemap décompressé au-delà de 50 Mo")
    return sortie


def lire_sitemap(contenu: bytes) -> tuple[list[str], list[str]]:
    """Renvoie (urls de pages, urls de sous-sitemaps)."""
    racine = xml_sur(_decompresser(contenu))
    tag = racine.tag.replace(NS, "")
    locs = [
        (e.text or "").strip()
        for e in racine.iter()
        if e.tag in (f"{NS}loc", "loc") and (e.text or "").strip()
    ]
    if tag == "sitemapindex":
        return [], locs
    return locs, []


def meme_site(url: str, url_racine: str) -> bool:
    h1 = hote_canonique(urllib.parse.urlsplit(url).hostname)
    h2 = hote_canonique(urllib.parse.urlsplit(url_racine).hostname)
    return bool(h1) and h1 == h2 and urllib.parse.urlsplit(url).scheme in ("http", "https")


def urls_du_site(
    recup: Recuperateur, robots: Robots, url_racine: str, sitemap_url: str, limite: int
) -> list[str]:
    """Pages déclarées dans le sitemap, du même site, autorisées par robots.txt, dédoublonnées."""
    a_lire = [sitemap_url]
    vus_sitemaps: set[str] = set()
    pages: dict[str, None] = {}  # dictionnaire : dédoublonne en gardant l'ordre
    while a_lire and len(vus_sitemaps) < MAX_SITEMAPS and len(pages) < limite:
        sm = a_lire.pop(0)
        if sm in vus_sitemaps or not meme_site(sm, url_racine) or not robots.autorise(sm):
            continue
        vus_sitemaps.add(sm)
        r = recup.get(sm)
        if r.statut != 200:
            raise SitemapIndisponible(f"{sm} : HTTP {r.statut}")
        urls, sous = lire_sitemap(r.contenu)
        a_lire.extend(sous)
        for u in urls:
            if meme_site(u, url_racine) and robots.autorise(u):
                pages[u.split("#", 1)[0]] = None
                if len(pages) >= limite:
                    break
    return list(pages)
