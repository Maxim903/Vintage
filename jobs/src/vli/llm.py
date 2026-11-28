"""Tâches LLM à sortie JSON validée par schéma, avec traçabilité.

Chaque appel :
- passe par ``PaidCallGuard`` (cache, budget, dry-run, journal des coûts) ;
- doit produire un JSON conforme au schéma Pydantic de la tâche, sinon il est relancé
  (``max_essais``) puis rejeté avec ``LlmSortieInvalide`` (mise en file de revue) ;
- renvoie le modèle, la version du prompt, la date et le score de confiance ;
- est marqué ``a_verifier`` sous le seuil de confiance.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from string import Template

from pydantic import BaseModel, ValidationError

from vli.costs import PaidCallGuard
from vli.ops import utcnow
from vli.providers.base import CallResult, PaidProvider, PaidRequest

SEUIL_CONFIANCE_DEFAUT = 0.7  # décision Q1 (provisoire), docs/decisions.md


class LlmSortieInvalide(RuntimeError):
    def __init__(self, message: str, brut: str | None = None):
        super().__init__(message)
        self.brut = brut


@dataclass(frozen=True)
class LlmJsonTask[T: BaseModel]:
    prompt_id: str
    version_prompt: str
    systeme: str
    gabarit: str  # string.Template : variables $nom
    schema: type[T]

    def rendre(self, variables: dict[str, str]) -> str:
        return Template(self.gabarit).substitute(variables)


@dataclass(frozen=True)
class LlmOutput[T: BaseModel]:
    valeur: T
    modele: str
    prompt_id: str
    version_prompt: str
    genere_le: datetime
    confiance: float
    a_verifier: bool


def _analyser[T: BaseModel](tache: LlmJsonTask[T], res: CallResult) -> T | None:
    """Valeur validée par le schéma, ou ``None`` si la réponse est inexploitable."""
    try:
        return tache.schema.model_validate(json.loads(str(res.data.get("texte", ""))))
    except (json.JSONDecodeError, ValidationError):
        return None


def _confiance(valeur: BaseModel) -> float:
    c = getattr(valeur, "confiance", None)
    if not isinstance(c, (int, float)):
        raise LlmSortieInvalide("Le schéma de sortie doit porter un champ 'confiance'")
    return float(c)


def executer_tache[T: BaseModel](
    guard: PaidCallGuard,
    provider: PaidProvider,
    tache: LlmJsonTask[T],
    variables: dict[str, str],
    *,
    tenant_id: str | None = None,
    seuil: float = SEUIL_CONFIANCE_DEFAUT,
    max_essais: int = 2,
) -> LlmOutput[T] | None:
    """Exécute la tâche ; ``None`` en dry-run."""
    utilisateur = tache.rendre(variables)
    schema_json = tache.schema.model_json_schema()
    dernier_brut: str | None = None
    derniere_erreur = ""
    for essai in range(1, max_essais + 1):
        req = PaidRequest(
            provider=provider.name,
            operation=tache.prompt_id,
            tenant_id=tenant_id,
            payload={
                "version_prompt": tache.version_prompt,
                "systeme": tache.systeme,
                "utilisateur": utilisateur,
                "schema": schema_json,
                "essai": essai,
            },
        )
        res = guard.call(provider, req, valider=lambda r: _analyser(tache, r) is not None)
        if res is None:
            return None
        dernier_brut = str(res.data.get("texte", ""))
        try:
            valeur = tache.schema.model_validate(json.loads(dernier_brut))
        except (json.JSONDecodeError, ValidationError) as exc:
            derniere_erreur = str(exc)
            continue
        confiance = _confiance(valeur)
        return LlmOutput(
            valeur=valeur,
            modele=res.modele or provider.name,
            prompt_id=tache.prompt_id,
            version_prompt=tache.version_prompt,
            genere_le=utcnow(),
            confiance=confiance,
            a_verifier=confiance < seuil,
        )
    raise LlmSortieInvalide(
        f"Sortie non conforme au schéma après {max_essais} essais : {derniere_erreur}",
        brut=dernier_brut,
    )
