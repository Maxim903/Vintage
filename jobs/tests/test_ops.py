from datetime import UTC, datetime, timedelta

import pytest

from vli.ops import LotDejaTraite, pipeline_run, retards_de_detection
from vli.warehouse import InMemoryWarehouse


def test_lot_reussi_non_rejoue():
    wh = InMemoryWarehouse()
    with pipeline_run(wh, "corpus", "2026-11-28") as ctx:
        ctx.nb_lignes = 3
    with pytest.raises(LotDejaTraite):
        with pipeline_run(wh, "corpus", "2026-11-28"):
            pass
    runs = wh.select("ops.pipeline_runs")
    assert [r["statut"] for r in runs] == ["SUCCES"]
    assert runs[0]["nb_lignes"] == 3


def test_lot_en_echec_trace_puis_repris():
    wh = InMemoryWarehouse()
    with pytest.raises(RuntimeError):
        with pipeline_run(wh, "corpus", "lot1"):
            raise RuntimeError("boum")
    with pipeline_run(wh, "corpus", "lot1"):
        pass
    statuts = [r["statut"] for r in wh.select("ops.pipeline_runs")]
    assert statuts == ["ECHEC", "SUCCES"]
    assert "boum" in wh.select("ops.pipeline_runs", {"statut": "ECHEC"})[0]["erreur"]


def test_dry_run_ne_marque_pas_le_lot_comme_traite():
    wh = InMemoryWarehouse()
    with pipeline_run(wh, "corpus", "lot1", dry_run=True):
        pass
    with pipeline_run(wh, "corpus", "lot1"):
        pass


def test_retard_de_detection_au_dela_de_48h():
    now = datetime(2026, 11, 28, 12, tzinfo=UTC)
    changements = [
        {"id": "vieux", "publie_le": now - timedelta(hours=49)},
        {"id": "recent", "publie_le": now - timedelta(hours=10)},
        {"id": "alerte", "publie_le": now - timedelta(hours=72), "alerte_emise_le": now},
    ]
    assert [c["id"] for c in retards_de_detection(changements, now)] == ["vieux"]
