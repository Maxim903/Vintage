"""Normalisation des URL de pages pour rapprocher sitemap, crawl et Search Console.

Search Console renvoie l'URL canonique vue par Google (``https://www.site.fr/page/``), le
sitemap peut donner ``https://site.fr/page``. Clé de rapprochement : hôte en minuscules sans
« www. », schéma ignoré, ports par défaut retirés, fragment retiré, barre finale retirée
(sauf la racine), requête conservée.
"""

from __future__ import annotations

import urllib.parse


def cle_url(url: str) -> str:
    p = urllib.parse.urlsplit(url.strip())
    hote = (p.hostname or "").lower().rstrip(".").removeprefix("www.")
    port = p.port
    if port and port not in (80, 443):
        hote = f"{hote}:{port}"
    chemin = p.path or "/"
    if len(chemin) > 1:
        chemin = chemin.rstrip("/") or "/"
    return hote + chemin + (f"?{p.query}" if p.query else "")
