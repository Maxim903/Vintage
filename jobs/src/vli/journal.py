"""Journal structuré (JSON sur la sortie standard, lu par Cloud Logging).

Le champ ``evenement`` alimente les métriques d'alerte définies dans Terraform :
``lot_echec`` et ``retard_detection_48h``.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from vli.ops import utcnow


def journaliser(evenement: str, severite: str = "INFO", **champs: Any) -> None:
    ligne = {"severity": severite, "evenement": evenement, "horodatage": utcnow().isoformat()}
    ligne.update(champs)
    print(json.dumps(ligne, ensure_ascii=False, default=str), file=sys.stdout, flush=True)
