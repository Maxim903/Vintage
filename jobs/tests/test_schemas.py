"""Contrôles des schémas BigQuery (warehouse/schemas), source unique pour Terraform."""

import json
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2] / "warehouse" / "schemas"
DATASETS = {"raw", "staging", "marts", "client", "ops"}
TYPES = {"STRING", "INT64", "FLOAT64", "BOOL", "DATE", "TIMESTAMP"}
SCHEMAS = sorted(RACINE.glob("*/*.json"))


def test_schemas_presents():
    noms = {f"{p.parent.name}.{p.stem}" for p in SCHEMAS}
    for requis in (
        "marts.changement_article",
        "client.client_page",
        "client.client_page_notion",
        "client.client_trafic_page",
        "client.client_alerte",
        "ops.pipeline_runs",
        "ops.fait_cout_api",
    ):
        assert requis in noms


@pytest.mark.parametrize("chemin", SCHEMAS, ids=lambda p: f"{p.parent.name}.{p.stem}")
def test_schema_valide(chemin: Path):
    assert chemin.parent.name in DATASETS
    s = json.loads(chemin.read_text())
    noms = [c["name"] for c in s["fields"]]
    assert len(noms) == len(set(noms))
    assert s.get("description")
    for c in s["fields"]:
        assert c["type"] in TYPES
        assert c["mode"] in {"NULLABLE", "REQUIRED", "REPEATED"}
    if "partition" in s:
        types = {c["name"]: c["type"] for c in s["fields"]}
        assert types[s["partition"]] in {"DATE", "TIMESTAMP"}
    for col in s.get("clustering", []):
        assert col in noms


@pytest.mark.parametrize(
    "chemin", [p for p in SCHEMAS if p.parent.name == "client"], ids=lambda p: p.stem
)
def test_tables_client_isolees_par_tenant(chemin: Path):
    s = json.loads(chemin.read_text())
    tenant = next(c for c in s["fields"] if c["name"] == "tenant_id")
    assert tenant["mode"] == "REQUIRED"
    assert s["clustering"][0] == "tenant_id"
