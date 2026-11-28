"""Lecture des fichiers XML d'articles de la base LEGI (DILA).

Structure attendue d'un article (extrait) :

    <ARTICLE>
      <META>
        <META_COMMUN><ID>LEGIARTI…</ID>…</META_COMMUN>
        <META_SPEC><META_ARTICLE>
          <NUM>L1221-19</NUM><ETAT>VIGUEUR</ETAT>
          <DATE_DEBUT>2008-05-01</DATE_DEBUT><DATE_FIN>2999-01-01</DATE_FIN>
        </META_ARTICLE></META_SPEC>
      </META>
      <CONTEXTE><TEXTE cid="LEGITEXT…"><TM><TITRE_TM>Partie législative</TITRE_TM>
        <TM><TITRE_TM>Livre Ier : …</TITRE_TM>…</TM></TM></TEXTE></CONTEXTE>
      <VERSIONS><VERSION etat="…"><LIEN_ART id="LEGIARTI…" debut="…" fin="…"/></VERSION></VERSIONS>
      <BLOC_TEXTUEL><CONTENU>… HTML …</CONTENU></BLOC_TEXTUEL>
    </ARTICLE>

Identifiant stable de l'article (``article_id``) : LEGIARTI de sa plus ancienne version
listée dans ``VERSIONS`` ; chaque version garde son propre LEGIARTI (``version_id``).
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET  # noqa: S405 (sérialisation uniquement)
from dataclasses import dataclass
from datetime import date

from defusedxml.ElementTree import fromstring as xml_sur

CODE_DU_TRAVAIL = "LEGITEXT000006072050"
DATE_FIN_OUVERTE = date(2999, 1, 1)

_BALISE_RE = re.compile(r"<[^>]+>")
_BLOC_RE = re.compile(r"(?i)<\s*(br|/p|/div|/li|/tr)\b[^>]*>")
_ESPACES_RE = re.compile(r"[ \t ]+")


@dataclass(frozen=True)
class VersionArticle:
    version_id: str
    article_id: str
    texte_id: str
    num: str | None
    etat: str
    date_debut: date | None
    date_fin: date | None
    texte_html: str
    chemin_section: tuple[str, ...]

    @property
    def texte(self) -> str:
        return texte_brut(self.texte_html)

    @property
    def livre(self) -> str | None:
        return next((s for s in self.chemin_section if s.lower().startswith("livre")), None)


def texte_brut(fragment_html: str) -> str:
    """HTML LEGI -> texte brut normalisé (paragraphes conservés, espaces réduits)."""
    s = _BLOC_RE.sub("\n", fragment_html)
    s = html.unescape(_BALISE_RE.sub("", s))
    lignes = [_ESPACES_RE.sub(" ", ligne).strip() for ligne in s.splitlines()]
    return "\n".join(ligne for ligne in lignes if ligne)


def _date(valeur: str | None) -> date | None:
    if not valeur:
        return None
    try:
        d = date.fromisoformat(valeur.strip())
    except ValueError:
        return None
    return None if d >= DATE_FIN_OUVERTE else d


def _texte_interne(el: ET.Element | None) -> str:
    """Contenu HTML d'un élément (sous-éléments inclus), sans la balise englobante."""
    if el is None:
        return ""
    morceaux = [el.text or ""]
    for enfant in el:
        morceaux.append(ET.tostring(enfant, encoding="unicode"))
    return "".join(morceaux).strip()


def lire_article(xml_octets: bytes) -> VersionArticle | None:
    """Analyse un fichier article ; ``None`` si ce n'est pas un article exploitable."""
    racine = xml_sur(xml_octets)  # protège des entités malveillantes
    if racine.tag != "ARTICLE":
        return None
    version_id = (racine.findtext("META/META_COMMUN/ID") or "").strip()
    if not version_id.startswith("LEGIARTI"):
        return None
    meta = racine.find("META/META_SPEC/META_ARTICLE")
    texte = racine.find("CONTEXTE/TEXTE")
    texte_id = (texte.get("cid") if texte is not None else None) or ""

    chemin = tuple(
        (t.text or "").strip()
        for t in racine.iterfind("CONTEXTE/TEXTE//TITRE_TM")
        if (t.text or "").strip()
    )

    versions: list[tuple[date, str]] = []
    for lien in racine.iterfind("VERSIONS/VERSION/LIEN_ART"):
        vid = lien.get("id") or ""
        debut = _date(lien.get("debut")) or date.min
        if vid.startswith("LEGIARTI"):
            versions.append((debut, vid))
    article_id = min(versions)[1] if versions else version_id

    return VersionArticle(
        version_id=version_id,
        article_id=article_id,
        texte_id=texte_id,
        num=(meta.findtext("NUM") or "").strip() or None if meta is not None else None,
        etat=((meta.findtext("ETAT") if meta is not None else None) or "INCONNU").strip(),
        date_debut=_date(meta.findtext("DATE_DEBUT")) if meta is not None else None,
        date_fin=_date(meta.findtext("DATE_FIN")) if meta is not None else None,
        texte_html=_texte_interne(racine.find("BLOC_TEXTUEL/CONTENU")),
        chemin_section=chemin,
    )


# Le Code du travail compte huit parties, chacune avec son propre « Livre Ier ».
# Le périmètre est donc une suite de préfixes de sections, comparés sans tenir compte
# de la casse (la DILA écrit parfois « LIVRE Ier »). Décision P1 : docs/decisions.md.
PERIMETRE_MVP: tuple[str, ...] = ("Première partie", "Livre Ier")


def _norme(s: str) -> str:
    return " ".join(s.split()).casefold()


def dans_perimetre(
    v: VersionArticle,
    texte_id: str = CODE_DU_TRAVAIL,
    sections: tuple[str, ...] = PERIMETRE_MVP,
) -> bool:
    """Vrai si l'article appartient au texte et si son chemin contient, dans l'ordre,
    une section commençant par chacun des préfixes de ``sections``."""
    if v.texte_id != texte_id:
        return False
    chemin = [_norme(c) for c in v.chemin_section]
    pos = 0
    for prefixe in sections:
        p = _norme(prefixe)
        while pos < len(chemin) and not chemin[pos].startswith(p):
            pos += 1
        if pos == len(chemin):
            return False
        pos += 1
    return True
