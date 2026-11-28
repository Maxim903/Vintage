"""Fournisseurs factices pour les tests et le développement local (aucun appel réseau)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from vli.providers.base import (
    CallEstimate,
    CallResult,
    EmailMessage,
    PaidRequest,
)

PRIX_FACTICE_PAR_1K_CARACTERES = 0.001


@dataclass
class FakeLlmProvider:
    """Renvoie la réponse produite par ``repondre(requete)`` ; compte les appels."""

    repondre: Callable[[PaidRequest], str]
    name: str = "fake-llm"
    modele: str = "fake-model-1"
    appels: int = 0

    def estimate(self, req: PaidRequest) -> CallEstimate:
        n = len(str(req.payload.get("utilisateur", ""))) + len(str(req.payload.get("systeme", "")))
        return CallEstimate(cout_eur=n / 1000 * PRIX_FACTICE_PAR_1K_CARACTERES, unites={"car": n})

    def execute(self, req: PaidRequest) -> CallResult:
        self.appels += 1
        est = self.estimate(req)
        return CallResult(
            data={"texte": self.repondre(req)},
            cout_eur=est.cout_eur,
            unites=est.unites,
            modele=self.modele,
        )


@dataclass
class FakeEmailProvider:
    """Enregistre les messages ; idempotent sur ``cle_idempotence``."""

    name: str = "fake-email"
    envoyes: dict[str, EmailMessage] = field(default_factory=dict)

    def send(self, message: EmailMessage) -> str:
        self.envoyes.setdefault(message.cle_idempotence, message)
        return f"fake-{message.cle_idempotence[:12]}"
