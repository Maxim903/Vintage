"""Source du corpus : base LEGI publiée par la DILA (Licence Ouverte Etalab).

Le répertoire public contient une archive complète (``Freemium_legi_global_*.tar.gz``)
et des incréments quotidiens (``LEGI_AAAAMMJJ-HHMMSS.tar.gz``). Chaque incrément contient
les fichiers XML des articles créés ou mis à jour, et une liste de suppressions.
"""

from __future__ import annotations

import re
import tarfile
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from vli.providers.base import CorpusIncrement

URL_DILA_LEGI = "https://echanges.dila.gouv.fr/OPENDATA/LEGI/"
_INCREMENT_RE = re.compile(r'href="(LEGI_(\d{8})-\d{6}\.tar\.gz)"')
_COMPLET_RE = re.compile(r'href="(Freemium_legi_global_(\d{8})-\d{6}\.tar\.gz)"')
_HORODATAGE_RE = re.compile(r"(\d{8}-\d{6})")
TAILLE_MAX_OCTETS = 8 * 1024**3


def _date(aaaammjj: str) -> date:
    return date(int(aaaammjj[:4]), int(aaaammjj[4:6]), int(aaaammjj[6:]))


def lister_depuis_index(
    index_html: str, base_url: str, depuis: date | None
) -> list[CorpusIncrement]:
    """Liste les livraisons à traiter, dans l'ordre de publication.

    - Sans état (``depuis`` vide) : la dernière archive complète, puis les incréments
      publiés après elle (comparaison à la seconde près : un incrément du même jour,
      plus tardif, est conservé).
    - Avec état : tous les incréments publiés depuis ce jour inclus. Ceux déjà traités
      avec succès sont écartés par le job (``ops.pipeline_runs``), pas par la date :
      un second incrément le même jour n'est donc jamais perdu.
    """
    out: list[CorpusIncrement] = []
    horodatage_min = ""
    if depuis is None:
        complets = sorted(_COMPLET_RE.findall(index_html), key=lambda m: m[0])
        if complets:
            nom, d = complets[-1]
            out.append(CorpusIncrement(nom, _date(d), base_url + nom, complet=True))
            horodatage_min = _horodatage(nom)
    for nom, d in sorted(set(_INCREMENT_RE.findall(index_html))):
        jour = _date(d)
        if depuis is not None and jour < depuis:
            continue
        if horodatage_min and _horodatage(nom) <= horodatage_min:
            continue
        out.append(CorpusIncrement(nom, jour, base_url + nom))
    return sorted(out, key=lambda i: (_horodatage(i.nom), not i.complet))


def _horodatage(nom: str) -> str:
    """« AAAAMMJJ-HHMMSS » extrait du nom de fichier (ordre lexicographique = chronologique)."""
    m = _HORODATAGE_RE.search(nom)
    return m.group(1) if m else ""


@dataclass
class DilaLegiSource:
    base_url: str = URL_DILA_LEGI
    timeout_s: int = 120
    name: str = "dila-legi"

    def _get(self, url: str) -> bytes:
        if not url.startswith(self.base_url):
            raise ValueError(f"URL hors de la source DILA : {url}")
        req = urllib.request.Request(url, headers={"User-Agent": "vli-corpus/0.1"})  # noqa: S310
        with urllib.request.urlopen(req, timeout=self.timeout_s) as r:  # noqa: S310
            data: bytes = r.read(TAILLE_MAX_OCTETS + 1)
        if len(data) > TAILLE_MAX_OCTETS:
            raise ValueError("Fichier DILA trop volumineux")
        return data

    def list_increments(self, depuis: date | None) -> list[CorpusIncrement]:
        index = self._get(self.base_url).decode("utf-8", errors="replace")
        return lister_depuis_index(index, self.base_url, depuis)

    def telecharger(self, increment: CorpusIncrement, destination: Path) -> Path:
        if not increment.url.startswith(self.base_url):
            raise ValueError(f"URL hors de la source DILA : {increment.url}")
        cible = destination / increment.nom
        req = urllib.request.Request(increment.url, headers={"User-Agent": "vli-corpus/0.1"})  # noqa: S310
        total = 0
        with urllib.request.urlopen(req, timeout=self.timeout_s) as r, cible.open("wb") as f:  # noqa: S310
            for bloc in iter(lambda: r.read(1 << 20), b""):
                total += len(bloc)
                if total > TAILLE_MAX_OCTETS:
                    raise ValueError("Fichier DILA trop volumineux")
                f.write(bloc)
        return cible


def fichiers_articles(archive: Path, texte_id: str) -> Iterator[tuple[str, bytes]]:
    """Parcourt une archive LEGI et renvoie les XML d'articles du texte demandé.

    Les chemins contiennent ``…/<LEGITEXT>/article/…/LEGIARTI….xml`` ; on filtre sur le
    LEGITEXT avant d'extraire, ce qui évite de lire les autres codes. Aucun fichier n'est
    écrit sur disque (pas de risque de traversée de répertoire).
    """
    with tarfile.open(archive, mode="r:*") as tar:
        for membre in tar:
            if not membre.isfile():
                continue
            nom = membre.name
            if f"/{texte_id}/" not in nom or "/article/" not in nom or not nom.endswith(".xml"):
                continue
            f = tar.extractfile(membre)
            if f is not None:
                yield nom, f.read()


def suppressions(archive: Path) -> list[str]:
    """Identifiants listés dans ``liste_suppression_legi.dat`` (journalisés, non appliqués)."""
    with tarfile.open(archive, mode="r:*") as tar:
        for membre in tar:
            if membre.isfile() and membre.name.endswith("liste_suppression_legi.dat"):
                f = tar.extractfile(membre)
                if f is not None:
                    lignes = f.read().decode("utf-8", errors="replace").splitlines()
                    return [ligne.strip() for ligne in lignes if ligne.strip()]
    return []
