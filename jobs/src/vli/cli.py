"""Point d'entrée des Cloud Run Jobs : ``vli <domaine> <action> [--dry-run]``."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from vli.journal import journaliser
from vli.storage import StockageBrut
from vli.warehouse import Warehouse


def _entrepot() -> Warehouse:
    projet = os.environ.get("VLI_PROJECT")
    if projet:
        from vli.bigquery_warehouse import BigQueryWarehouse

        return BigQueryWarehouse(projet)
    from vli.warehouse import InMemoryWarehouse

    journaliser("entrepot_memoire", "WARNING", message="VLI_PROJECT absent : entrepôt en mémoire")
    return InMemoryWarehouse()


def _stockage() -> StockageBrut:
    bucket = os.environ.get("VLI_BUCKET_BRUT")
    if bucket:
        from vli.storage import StockageGcs

        return StockageGcs(bucket)
    from vli.storage import StockageLocal

    return StockageLocal(Path(os.environ.get("VLI_STOCKAGE_LOCAL", "data/brut")))


def corpus_quotidien(args: argparse.Namespace) -> int:
    from vli.corpus.job import corpus_quotidien as job
    from vli.corpus.source_dila import DilaLegiSource

    bilans = job(_entrepot(), _stockage(), DilaLegiSource(), dry_run=args.dry_run)
    for b in bilans:
        journaliser(
            "corpus_lot",
            increment=b.increment,
            deja_traite=b.deja_traite,
            articles_lus=b.articles_lus,
            versions_perimetre=b.versions_perimetre,
            changements=len(b.changements),
            dry_run=args.dry_run,
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vli")
    parser.add_argument(
        "--dry-run", action="store_true", help="estime et journalise sans rien écrire ni payer"
    )
    sous = parser.add_subparsers(dest="domaine", required=True)
    corpus = sous.add_parser("corpus").add_subparsers(dest="action", required=True)
    corpus.add_parser("quotidien").set_defaults(fn=corpus_quotidien)
    args = parser.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
