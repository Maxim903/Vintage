"""Fabrique d'archives LEGI d'exemple, au format des livraisons DILA."""

from __future__ import annotations

import io
import tarfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from vli.providers.base import CorpusIncrement

CT = "LEGITEXT000006072050"


def article_xml(
    version_id: str,
    num: str,
    etat: str,
    debut: str,
    fin: str,
    texte: str,
    versions: list[tuple[str, str, str, str]],
    *,
    texte_id: str = CT,
    partie: str = "Première partie : Les relations individuelles de travail",
    livre: str = "Livre Ier : Dispositions préliminaires",
) -> bytes:
    liens = "".join(
        f'<VERSION etat="{e}"><LIEN_ART debut="{d}" etat="{e}" fin="{f}" id="{i}" '
        f'num="{num}" origine="LEGI"/></VERSION>'
        for i, e, d, f in versions
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<ARTICLE>
<META>
<META_COMMUN><ID>{version_id}</ID><ANCIEN_ID/><ORIGINE>LEGI</ORIGINE>
<URL>article/LEGI/ARTI/{version_id}.xml</URL><NATURE>Article</NATURE></META_COMMUN>
<META_SPEC><META_ARTICLE><NUM>{num}</NUM><ETAT>{etat}</ETAT>
<DATE_DEBUT>{debut}</DATE_DEBUT><DATE_FIN>{fin}</DATE_FIN><TYPE>AUTONOME</TYPE>
</META_ARTICLE></META_SPEC>
</META>
<CONTEXTE><TEXTE autorite="" cid="{texte_id}" date_publi="1973-01-01" nature="CODE">
<TITRE_TXT c_titre_court="Code du travail">Code du travail</TITRE_TXT>
<TM><TITRE_TM id="LEGISCTA1">Partie législative</TITRE_TM>
<TM><TITRE_TM id="LEGISCTA2">{partie}</TITRE_TM>
<TM><TITRE_TM id="LEGISCTA3">{livre}</TITRE_TM>
<TM><TITRE_TM id="LEGISCTA4">Titre II : Droits et libertés dans l'entreprise</TITRE_TM>
<TM><TITRE_TM id="LEGISCTA5">Chapitre unique.</TITRE_TM>
</TM></TM></TM></TM></TM></TEXTE></CONTEXTE>
<VERSIONS>{liens}</VERSIONS>
<NOTA><CONTENU/></NOTA>
<BLOC_TEXTUEL><CONTENU>{texte}</CONTENU></BLOC_TEXTUEL>
</ARTICLE>""".encode()


def chemin_article(version_id: str, texte_id: str = CT) -> str:
    return (
        "20261127-213000/legi/global/code_et_TNC_en_vigueur/code_en_vigueur/LEGI/TEXT/00/00/06/07/"
        f"20/{texte_id}/article/LEGI/ARTI/00/00/{version_id}.xml"
    )


def archive(fichiers: dict[str, bytes], suppr: list[str] | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        contenus = dict(fichiers)
        if suppr is not None:
            contenus["20261127-213000/liste_suppression_legi.dat"] = "\n".join(suppr).encode()
        for nom, data in contenus.items():
            info = tarfile.TarInfo(nom)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@dataclass
class SourceFactice:
    """Source LEGI en mémoire ; mêmes règles de listage que la source DILA."""

    livraisons: list[tuple[CorpusIncrement, bytes]] = field(default_factory=list)
    name: str = "legi-factice"
    telechargements: int = 0

    def ajouter(self, nom: str, jour: date, data: bytes, complet: bool = False) -> None:
        self.livraisons.append((CorpusIncrement(nom, jour, f"memoire://{nom}", complet), data))

    def list_increments(self, depuis: date | None) -> list[CorpusIncrement]:
        # Même règle que la source DILA : le jour du dernier lot traité est inclus.
        return [i for i, _ in self.livraisons if depuis is None or i.date_publication >= depuis]

    def telecharger(self, increment: CorpusIncrement, destination: Path) -> Path:
        self.telechargements += 1
        data = next(d for i, d in self.livraisons if i.nom == increment.nom)
        cible = destination / increment.nom
        cible.write_bytes(data)
        return cible
