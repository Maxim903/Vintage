"""Fournisseur LLM : Vertex AI (Gemini) en région UE, via l'API REST ``generateContent``.

Configuration (variables d'environnement, aucune valeur secrète) :
- ``VLI_LLM_MODELE``   : identifiant du modèle publié par Google (obligatoire) ;
- ``VLI_LLM_REGION``   : région Vertex AI (défaut ``europe-west9``, UE obligatoire) ;
- ``VLI_LLM_PRIX_ENTREE_1M`` / ``VLI_LLM_PRIX_SORTIE_1M`` : prix en euros par million de
  jetons, servant à l'estimation (dry-run, budget) et au journal des coûts.
L'authentification utilise le compte de service du job (aucune clé).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any

from vli.providers.base import CallEstimate, CallResult, PaidRequest

CARACTERES_PAR_JETON = 4.0
SORTIE_ESTIMEE_JETONS = 800


@dataclass
class VertexGeminiProvider:
    projet: str
    modele: str
    region: str = "europe-west9"
    prix_entree_1m_eur: float = 0.0
    prix_sortie_1m_eur: float = 0.0
    name: str = "vertex-ai"
    timeout_s: float = 120.0

    def __post_init__(self) -> None:
        if not self.region.startswith("europe-"):
            raise ValueError("Le LLM doit être appelé dans une région de l'UE")
        if self.prix_entree_1m_eur <= 0 or self.prix_sortie_1m_eur <= 0:
            raise ValueError("Prix du modèle non configurés : estimation et budget impossibles")

    @classmethod
    def depuis_env(cls, projet: str) -> VertexGeminiProvider:
        return cls(
            projet=projet,
            modele=os.environ["VLI_LLM_MODELE"],
            region=os.environ.get("VLI_LLM_REGION", "europe-west9"),
            prix_entree_1m_eur=float(os.environ.get("VLI_LLM_PRIX_ENTREE_1M", "0")),
            prix_sortie_1m_eur=float(os.environ.get("VLI_LLM_PRIX_SORTIE_1M", "0")),
        )

    def _cout(self, entree: float, sortie: float) -> float:
        return (entree * self.prix_entree_1m_eur + sortie * self.prix_sortie_1m_eur) / 1e6

    def estimate(self, req: PaidRequest) -> CallEstimate:
        car = len(str(req.payload.get("systeme", ""))) + len(
            str(req.payload.get("utilisateur", ""))
        )
        car += len(json.dumps(req.payload.get("schema", {})))
        entree = car / CARACTERES_PAR_JETON
        return CallEstimate(
            cout_eur=self._cout(entree, SORTIE_ESTIMEE_JETONS),
            unites={
                "jetons_entree_estimes": entree,
                "jetons_sortie_estimes": SORTIE_ESTIMEE_JETONS,
            },
        )

    def execute(self, req: PaidRequest) -> CallResult:
        import google.auth
        from google.auth.transport.requests import AuthorizedSession

        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        session = AuthorizedSession(creds)
        url = (
            f"https://{self.region}-aiplatform.googleapis.com/v1/projects/{self.projet}"
            f"/locations/{self.region}/publishers/google/models/{self.modele}:generateContent"
        )
        corps: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": req.payload["systeme"]}]},
            "contents": [{"role": "user", "parts": [{"text": req.payload["utilisateur"]}]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
            },
        }
        r = session.post(url, json=corps, timeout=self.timeout_s)
        r.raise_for_status()
        data = r.json()
        texte = "".join(
            p.get("text", "")
            for c in data.get("candidates", [])[:1]
            for p in c.get("content", {}).get("parts", [])
        )
        usage = data.get("usageMetadata", {})
        entree = float(usage.get("promptTokenCount", 0))
        sortie = float(usage.get("candidatesTokenCount", 0))
        return CallResult(
            data={"texte": texte},
            cout_eur=self._cout(entree, sortie),
            unites={"jetons_entree": entree, "jetons_sortie": sortie},
            modele=data.get("modelVersion") or self.modele,
        )
