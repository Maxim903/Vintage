"""Interfaces communes des fournisseurs externes.

Tous les fournisseurs (LLM, e-mail, corpus, données SEO) implémentent ces protocoles,
pour pouvoir en changer sans toucher au code métier. Les fournisseurs payants passent
obligatoirement par ``vli.costs.PaidCallGuard`` (cache, idempotence, budget, dry-run,
journal des coûts).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Protocol


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


@dataclass(frozen=True)
class PaidRequest:
    """Requête vers un fournisseur payant. Sa clé d'idempotence est un hash stable."""

    provider: str
    operation: str
    payload: dict[str, Any]
    tenant_id: str | None = None

    def key(self) -> str:
        """Hash de la requête. Une requête portant sur les données d'un client inclut son
        ``tenant_id`` : le cache n'est jamais partagé entre clients (aucune réutilisation
        croisée), et chaque client paie et voit journalisé son propre appel. Les requêtes sur
        le corpus partagé (sans tenant) gardent une clé commune."""
        parties: list[Any] = [self.provider, self.operation, self.payload]
        if self.tenant_id:
            parties.append({"tenant_id": self.tenant_id})
        return hashlib.sha256(canonical_json(parties).encode()).hexdigest()


@dataclass(frozen=True)
class CallEstimate:
    cout_eur: float
    unites: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class CallResult:
    data: dict[str, Any]
    cout_eur: float
    unites: dict[str, float] = field(default_factory=dict)
    modele: str | None = None


class PaidProvider(Protocol):
    """Fournisseur facturé à l'appel (LLM, DataForSEO…)."""

    name: str

    def estimate(self, req: PaidRequest) -> CallEstimate: ...

    def execute(self, req: PaidRequest) -> CallResult: ...


# --- E-mail ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EmailMessage:
    destinataire: str
    sujet: str
    html: str
    texte: str
    cle_idempotence: str
    tags: tuple[str, ...] = ()


class EmailProvider(Protocol):
    name: str

    def send(self, message: EmailMessage) -> str:
        """Envoie le message et renvoie l'identifiant du fournisseur."""
        ...


# --- Corpus ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CorpusIncrement:
    """Un fichier de livraison du corpus (archive complète ou incrément quotidien)."""

    nom: str
    date_publication: date
    url: str
    complet: bool = False


class CorpusSource(Protocol):
    name: str

    def list_increments(self, depuis: date | None) -> list[CorpusIncrement]: ...

    def telecharger(self, increment: CorpusIncrement, destination: Path) -> Path:
        """Télécharge la livraison dans ``destination`` (flux, sans tout charger en mémoire)."""
        ...
