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


def _stockage_clients() -> StockageBrut:
    """Pages des clients : bucket séparé, sans verrou de rétention (effaçable pour le RGPD)."""
    bucket = os.environ.get("VLI_BUCKET_CLIENTS")
    if bucket:
        from vli.storage import StockageGcs

        return StockageGcs(bucket)
    from vli.storage import StockageLocal

    return StockageLocal(Path(os.environ.get("VLI_STOCKAGE_LOCAL", "data/brut")))


def rgpd_purger(args: argparse.Namespace) -> int:
    from vli.bigquery_warehouse import BigQueryWarehouse, supprimer_tenant_bigquery
    from vli.rgpd import purger
    from vli.sites import DepotSitesSupabase
    from vli.trafic.google import revoquer_connexion

    wh = _entrepot_partage()
    if not isinstance(wh, BigQueryWarehouse):
        raise SystemExit("La purge exige l'entrepôt BigQuery (VLI_PROJECT)")
    cle = os.environ["KMS_CLE_JETONS"]
    bilan = purger(
        DepotSitesSupabase.depuis_env(),
        lambda t, tables: supprimer_tenant_bigquery(wh, t, tables),
        _stockage_clients(),
        lambda c, chez_google: revoquer_connexion(c, cle, chez_google),
        dry_run=args.dry_run,
    )
    journaliser(
        "rgpd_purge",
        tenants=len(bilan.tenants),
        lignes=bilan.lignes_bigquery,
        objets=bilan.objets_stockage,
        jetons=bilan.jetons_revoques,
        dry_run=args.dry_run,
    )
    return 0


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


def _llm(args: argparse.Namespace):  # type: ignore[no-untyped-def]
    """Fournisseur LLM et garde-fou. Sans ``--autoriser-appels-payants``, le LLM ne
    tourne qu'en estimation (dry-run) : aucun appel payant sans accord explicite."""
    from vli.costs import Budget, PaidCallGuard
    from vli.providers.vertex import VertexGeminiProvider

    if args.sans_llm:
        return None, None
    if not os.environ.get("VLI_LLM_MODELE"):
        # LLM non configuré dans l'environnement : citations explicites seulement.
        journaliser("llm_non_configure", "WARNING", message="VLI_LLM_MODELE absent")
        return None, None
    provider = VertexGeminiProvider.depuis_env(os.environ["VLI_PROJECT"])
    payant = getattr(args, "autoriser_appels_payants", False) and not args.dry_run
    if not payant:
        journaliser(
            "llm_estimation_seule",
            "WARNING",
            message="appels LLM estimés seulement (--autoriser-appels-payants absent)",
        )
    guard = PaidCallGuard(
        _entrepot_partage(),
        Budget(plafond_lot_eur=float(os.environ.get("VLI_BUDGET_LOT_EUR", "5"))),
        lot_id=f"{args.domaine}-{args.action}",
        dry_run=not payant,
    )
    return guard, provider


_ENTREPOT: Warehouse | None = None


def _entrepot_partage() -> Warehouse:
    global _ENTREPOT
    _ENTREPOT = _ENTREPOT or _entrepot()
    return _ENTREPOT


def notions_extraire(args: argparse.Namespace) -> int:
    from vli.rattachement.notions import extraire_notions

    guard, provider = _llm(args)
    if guard is None or provider is None:
        return 0
    bilan = extraire_notions(_entrepot_partage(), guard, provider, limite=args.limite)
    journaliser(
        "notions_extraites",
        a_traiter=bilan.articles_a_traiter,
        traites=bilan.articles_traites,
        en_revue=bilan.en_revue,
        estimation=guard.rapport.resume() if guard.dry_run else None,
    )
    return 0


def crawl_hebdomadaire(args: argparse.Namespace) -> int:
    from vli.crawl.job import crawler_site
    from vli.rattachement.pages import charger_referentiel
    from vli.sites import DepotSitesSupabase

    wh = _entrepot_partage()
    guard, provider = _llm(args)
    ref = charger_referentiel(wh)
    sites = DepotSitesSupabase.depuis_env().sites_actifs()
    if args.site:
        sites = [s for s in sites if s.id == args.site]
    echecs = 0
    for site in sites:
        if guard is not None:
            guard.budget.plafond_tenant_mois_eur = site.budget_llm_eur_mois
        try:
            crawler_site(
                wh,
                _stockage_clients(),
                site,
                ref,
                guard=guard,
                provider=provider,
                dry_run=args.dry_run,
            )
        except Exception:  # noqa: BLE001 (un site en échec n'arrête pas les autres ; tracé)
            echecs += 1
    if guard is not None and guard.dry_run:
        journaliser("estimation_llm", resume=guard.rapport.resume())
    return 1 if echecs else 0


def alertes_generer(args: argparse.Namespace) -> int:
    from vli.alertes.job import Destinataires, alertes_du_jour
    from vli.providers.base import EmailProvider
    from vli.providers.brevo import BrevoEmailProvider
    from vli.providers.fake import FakeEmailProvider
    from vli.sites import DepotSitesSupabase

    depot = DepotSitesSupabase.depuis_env()
    tenants = [Destinataires(t, tuple(e)) for t, e in depot.destinataires().items()]
    email: EmailProvider = FakeEmailProvider() if args.dry_run else BrevoEmailProvider.depuis_env()
    bilan = alertes_du_jour(
        _entrepot_partage(), tenants, email, os.environ.get("VLI_URL_APP", ""), dry_run=args.dry_run
    )
    return 1 if bilan.retards else 0


def sync_statuts(args: argparse.Namespace) -> int:
    from vli.alertes.sync import synchroniser_statuts
    from vli.sites import DepotSitesSupabase

    n = (
        0
        if args.dry_run
        else synchroniser_statuts(
            _entrepot_partage(), DepotSitesSupabase.depuis_env().statuts_alertes()
        )
    )
    journaliser("statuts_synchronises", nb=n, dry_run=args.dry_run)
    return 0


def sync_search_console(args: argparse.Namespace) -> int:
    from vli.sites import DepotSitesSupabase
    from vli.trafic.google import ClientGoogleSearchConsole
    from vli.trafic.search_console import Connexion, recuperer_trafic

    connexions = [
        Connexion(
            str(c["id"]),
            str(c["tenant_id"]),
            str(c["site_id"]),
            str(c["propriete_gsc"]),
            str(c["secret_ref"]),
        )
        for c in DepotSitesSupabase.depuis_env().connexions_search_console()
    ]
    bilan = recuperer_trafic(
        _entrepot_partage(),
        connexions,
        ClientGoogleSearchConsole.depuis_env(),
        dry_run=args.dry_run,
    )
    journaliser(
        "trafic_recupere",
        connexions=bilan.connexions,
        lignes=bilan.lignes,
        acces_perdus=len(bilan.acces_perdus),
        dry_run=args.dry_run,
    )
    return 0


def qualite_precision(args: argparse.Namespace) -> int:
    from vli.qualite import SEUIL_PRECISION, enregistrer, precision_alertes
    from vli.sites import DepotSitesSupabase

    wh = _entrepot_partage()
    tenants = list(DepotSitesSupabase.depuis_env().destinataires())
    mesures = precision_alertes(wh, tenants)
    if not args.dry_run:
        enregistrer(wh, mesures)
    for m in mesures:
        journaliser(
            "qualite",
            metrique=m.metrique,
            perimetre=m.perimetre,
            valeur=m.valeur,
            effectif=m.effectif,
            objectif=SEUIL_PRECISION,
        )
    return 0


def qualite_evaluer(args: argparse.Namespace) -> int:
    from vli.qualite import evaluer, lire_jeu
    from vli.rattachement.citations import extraire_citations

    jeu = Path(args.jeu)
    mesures = evaluer(
        lire_jeu(jeu), lambda c: {x.num for x in extraire_citations(c.texte)}, jeu.stem
    )
    for m in mesures:
        valeur = "—" if m.valeur is None else f"{m.valeur:.1%}"
        print(f"{m.metrique} ({m.perimetre}) : {valeur} sur {m.effectif}")
    return 0


def main(argv: list[str] | None = None) -> int:
    # --dry-run est accepté avant ou après la commande : `vli --dry-run corpus quotidien`
    # comme `vli corpus quotidien --dry-run`.
    commun = argparse.ArgumentParser(add_help=False)
    commun.add_argument(
        "--dry-run",
        action="store_true",
        default=argparse.SUPPRESS,
        help="estime et journalise sans rien écrire ni payer",
    )
    parser = argparse.ArgumentParser(prog="vli", parents=[commun])
    sous = parser.add_subparsers(dest="domaine", required=True)
    corpus = sous.add_parser("corpus").add_subparsers(dest="action", required=True)
    corpus.add_parser("quotidien", parents=[commun]).set_defaults(fn=corpus_quotidien)

    llm = argparse.ArgumentParser(add_help=False)
    llm.add_argument("--sans-llm", action="store_true", help="citations explicites seulement")
    llm.add_argument(
        "--autoriser-appels-payants",
        action="store_true",
        help="sans ce drapeau, les appels LLM sont seulement estimés",
    )
    notions = sous.add_parser("notions").add_subparsers(dest="action", required=True)
    p = notions.add_parser("extraire", parents=[commun, llm])
    p.add_argument("--limite", type=int, default=None)
    p.set_defaults(fn=notions_extraire)
    crawl = sous.add_parser("crawl").add_subparsers(dest="action", required=True)
    p = crawl.add_parser("hebdomadaire", parents=[commun, llm])
    p.add_argument("--site", default=None, help="identifiant d'un seul site")
    p.set_defaults(fn=crawl_hebdomadaire)
    alertes = sous.add_parser("alertes").add_subparsers(dest="action", required=True)
    alertes.add_parser("generer", parents=[commun]).set_defaults(fn=alertes_generer)
    sync = sous.add_parser("sync").add_subparsers(dest="action", required=True)
    sync.add_parser("statuts", parents=[commun]).set_defaults(fn=sync_statuts)
    sync.add_parser("search-console", parents=[commun]).set_defaults(fn=sync_search_console)
    rgpd = sous.add_parser("rgpd").add_subparsers(dest="action", required=True)
    rgpd.add_parser("purger", parents=[commun]).set_defaults(fn=rgpd_purger)
    qualite = sous.add_parser("qualite").add_subparsers(dest="action", required=True)
    qualite.add_parser("precision", parents=[commun]).set_defaults(fn=qualite_precision)
    p = qualite.add_parser("evaluer", parents=[commun])
    p.add_argument("--jeu", required=True, help="CSV annoté (voir docs/qualite)")
    p.set_defaults(fn=qualite_evaluer)
    args = parser.parse_args(argv)
    args.dry_run = getattr(args, "dry_run", False)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
