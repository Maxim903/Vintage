"""Client HTTP poli pour le crawl des sites clients.

- Au plus une requête par seconde et par hôte (ou le ``Crawl-delay`` de robots.txt s'il
  est plus long).
- Requêtes conditionnelles (``If-None-Match`` / ``If-Modified-Since``) : crawl incrémental.
- Taille de réponse plafonnée, délai d'attente, redirections limitées au même hôte.
"""

from __future__ import annotations

import ipaddress
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

USER_AGENT = "VintageLegalBot/0.1 (veille d'impact reglementaire ; crawl autorise par le site)"
JETON_ROBOTS = "VintageLegalBot"
TAILLE_MAX_OCTETS = 5 * 1024 * 1024
INTERVALLE_MIN_S = 1.0


@dataclass(frozen=True)
class Reponse:
    url: str
    statut: int
    contenu: bytes
    etag: str | None = None
    last_modified: str | None = None
    type_contenu: str | None = None

    @property
    def non_modifie(self) -> bool:
        return self.statut == 304


class Recuperateur(Protocol):
    def get(
        self, url: str, *, etag: str | None = None, last_modified: str | None = None
    ) -> Reponse: ...


@dataclass
class Cadenceur:
    """Impose un intervalle minimal entre deux requêtes vers un même hôte."""

    intervalle_s: float = INTERVALLE_MIN_S
    horloge: Callable[[], float] = time.monotonic
    dormir: Callable[[float], None] = time.sleep
    derniers: dict[str, float] = field(default_factory=dict)

    def attendre(self, hote: str, intervalle_s: float | None = None) -> None:
        pas = max(self.intervalle_s, intervalle_s or 0.0)
        dernier = self.derniers.get(hote)
        if dernier is not None:
            reste = pas - (self.horloge() - dernier)
            if reste > 0:
                self.dormir(reste)
        self.derniers[hote] = self.horloge()


class DestinationInterdite(ValueError):
    """URL pointant vers une adresse privée, locale ou réservée (protection SSRF)."""


def hote_canonique(hote: str | None) -> str:
    return (hote or "").lower().rstrip(".").removeprefix("www.")


def verifier_destination(url: str, resoudre: Callable[[str], list[str]] | None = None) -> None:
    """Refuse toute URL dont l'hôte résout vers une adresse non publique.

    Le crawl visite des sites déclarés par les clients : sans ce contrôle, un site pointant
    vers 127.0.0.1, 10.0.0.0/8, 169.254.169.254 (métadonnées cloud)… ferait interroger des
    services internes par le job.
    """
    parties = urllib.parse.urlsplit(url)
    if parties.scheme not in ("http", "https") or not parties.hostname:
        raise DestinationInterdite(f"URL refusée : {url}")
    if parties.port not in (None, 80, 443):
        raise DestinationInterdite(f"Port refusé : {url}")
    adresses = (resoudre or _resoudre)(parties.hostname)
    if not adresses:
        raise DestinationInterdite(f"Hôte introuvable : {parties.hostname}")
    for a in adresses:
        ip = ipaddress.ip_address(a.split("%", 1)[0])
        if not ip.is_global or ip.is_multicast:
            raise DestinationInterdite(f"Adresse non publique refusée : {parties.hostname}")


def _resoudre(hote: str) -> list[str]:
    try:
        return sorted({str(i[4][0]) for i in socket.getaddrinfo(hote, None)})
    except socket.gaierror:
        return []


class _RedirectionsControlees(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        avant = hote_canonique(urllib.parse.urlsplit(req.full_url).hostname)
        apres = hote_canonique(urllib.parse.urlsplit(newurl).hostname)
        if avant != apres:
            return None  # redirection vers un autre site : non suivie (www. accepté)
        verifier_destination(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@dataclass
class RecuperateurHttp:
    cadenceur: Cadenceur = field(default_factory=Cadenceur)
    delais_robots: dict[str, float] = field(default_factory=dict)
    timeout_s: float = 20.0

    def __post_init__(self) -> None:
        self._ouvreur = urllib.request.build_opener(_RedirectionsControlees())

    def get(
        self, url: str, *, etag: str | None = None, last_modified: str | None = None
    ) -> Reponse:
        verifier_destination(url)
        parties = urllib.parse.urlsplit(url)
        assert parties.hostname is not None  # vérifié ci-dessus
        self.cadenceur.attendre(parties.hostname, self.delais_robots.get(parties.hostname))
        entetes = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xml;q=0.9,*/*;q=0.5"}
        if etag:
            entetes["If-None-Match"] = etag
        if last_modified:
            entetes["If-Modified-Since"] = last_modified
        req = urllib.request.Request(url, headers=entetes)  # noqa: S310 (schéma vérifié)
        try:
            with self._ouvreur.open(req, timeout=self.timeout_s) as r:
                contenu = r.read(TAILLE_MAX_OCTETS + 1)
                if len(contenu) > TAILLE_MAX_OCTETS:
                    contenu = contenu[:TAILLE_MAX_OCTETS]
                return Reponse(
                    url=r.geturl(),
                    statut=r.status,
                    contenu=contenu,
                    etag=r.headers.get("ETag"),
                    last_modified=r.headers.get("Last-Modified"),
                    type_contenu=r.headers.get("Content-Type"),
                )
        except urllib.error.HTTPError as e:
            return Reponse(url=url, statut=e.code, contenu=b"")
