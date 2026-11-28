"""Extraction du titre et du texte principal d'une page HTML (sans dépendance externe)."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser

IGNORES = {
    "script",
    "style",
    "noscript",
    "template",
    "svg",
    "nav",
    "header",
    "footer",
    "aside",
    "form",
}
BLOCS = {
    "p",
    "div",
    "li",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "br",
    "tr",
    "section",
    "article",
    "td",
}
_ESPACES = re.compile(r"[ \t ]+")


@dataclass(frozen=True)
class Page:
    titre: str | None
    texte: str


class _Analyseur(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.profondeur_ignoree = 0
        self.dans_titre = False
        self.titre: list[str] = []
        self.morceaux: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in IGNORES:
            self.profondeur_ignoree += 1
        elif tag == "title":
            self.dans_titre = True
        elif tag in BLOCS:
            self.morceaux.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in IGNORES and self.profondeur_ignoree:
            self.profondeur_ignoree -= 1
        elif tag == "title":
            self.dans_titre = False
        elif tag in BLOCS:
            self.morceaux.append("\n")

    def handle_data(self, data: str) -> None:
        if self.dans_titre:
            self.titre.append(data)
        elif not self.profondeur_ignoree:
            self.morceaux.append(data)


def extraire(contenu: bytes, encodage: str = "utf-8") -> Page:
    a = _Analyseur()
    a.feed(contenu.decode(encodage, errors="replace"))
    lignes = [_ESPACES.sub(" ", ligne).strip() for ligne in "".join(a.morceaux).splitlines()]
    titre = html.unescape(" ".join("".join(a.titre).split())) or None
    return Page(titre=titre, texte="\n".join(ligne for ligne in lignes if ligne))
