"""Fournisseur d'e-mail transactionnel : Brevo (API v3, hébergement UE).

La clé d'API vient de Secret Manager (variable ``BREVO_API_KEY``), jamais du code.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass

from vli.config import requise
from vli.providers.base import EmailMessage

URL_BREVO = "https://api.brevo.com/v3/smtp/email"


@dataclass
class BrevoEmailProvider:
    cle_api: str
    expediteur: str
    nom_expediteur: str = "Vintage Legal Intelligence"
    name: str = "brevo"
    timeout_s: float = 30.0

    @classmethod
    def depuis_env(cls) -> BrevoEmailProvider:
        return cls(requise("BREVO_API_KEY"), requise("VLI_EMAIL_EXPEDITEUR"))

    def send(self, message: EmailMessage) -> str:
        corps = {
            "sender": {"email": self.expediteur, "name": self.nom_expediteur},
            "to": [{"email": message.destinataire}],
            "subject": message.sujet,
            "htmlContent": message.html,
            "textContent": message.texte,
            "tags": list(message.tags),
            # Clé de déduplication prise en charge par l'API Brevo.
            "headers": {"idempotencyKey": message.cle_idempotence},
        }
        req = urllib.request.Request(  # noqa: S310 (URL fixe en https)
            URL_BREVO,
            data=json.dumps(corps).encode(),
            headers={
                "api-key": self.cle_api,
                "content-type": "application/json",
                "accept": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout_s) as r:  # noqa: S310
            return str(json.loads(r.read()).get("messageId", ""))
