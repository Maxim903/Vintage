"""Garde-fous sur la configuration Terraform (sans accès au cloud)."""

import re
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2] / "infra" / "terraform"


def _jobs_connus() -> set[str]:
    main = (RACINE / "modules" / "plateforme" / "main.tf").read_text()
    bloc = main[
        main.index("jobs_connus = {") : main.index("jobs = { for k, v in local.jobs_connus")
    ]
    return set(re.findall(r"^    (\w+)\s*=\s*\{", bloc, re.M))


@pytest.mark.parametrize("env", ["dev", "preprod", "prod"])
def test_tous_les_jobs_sont_actifs(env):
    """Un job oublié dans jobs_actifs n'est jamais planifié (ex. purge RGPD)."""
    texte = (RACINE / "envs" / env / "main.tf").read_text()
    liste = re.search(r"jobs_actifs\s*=\s*\[(.*?)\]", texte)
    assert liste is not None
    actifs = set(re.findall(r'"(\w+)"', liste.group(1)))
    assert _jobs_connus() == {"corpus", "crawl", "alertes", "sync", "trafic", "rgpd"}
    assert actifs == _jobs_connus()
