from datetime import date
from pathlib import Path

import pytest
from legi_fixtures import CT, SourceFactice, archive, article_xml, chemin_article

from vli.corpus.changements import detecter, differentiel
from vli.corpus.job import corpus_quotidien, traiter_increment
from vli.corpus.legi_xml import dans_perimetre, lire_article, texte_brut
from vli.corpus.source_dila import lister_depuis_index
from vli.storage import ObjetDejaPresent, StockageLocal
from vli.warehouse import InMemoryWarehouse

A1V1, A1V2 = "LEGIARTI000000000001", "LEGIARTI000000000002"
A2V1 = "LEGIARTI000000000010"
A4V1 = "LEGIARTI000000000020"
LIVRE2 = "LEGIARTI000000000030"
AUTRE_CODE = "LEGIARTI000000000040"

TEXTE_V1 = "<p>La période d'essai du salarié a une durée maximale de deux mois.</p>"
TEXTE_V2 = (
    "<p>La période d'essai du salarié a une durée maximale de trois mois.</p>"
    "<p>Elle peut être renouvelée une fois.</p>"
)


def _archive_complete() -> bytes:
    return archive(
        {
            chemin_article(A1V1): article_xml(
                A1V1,
                "L1221-19",
                "VIGUEUR",
                "2008-06-27",
                "2999-01-01",
                TEXTE_V1,
                [(A1V1, "VIGUEUR", "2008-06-27", "2999-01-01")],
            ),
            chemin_article(A2V1): article_xml(
                A2V1,
                "L1221-20",
                "VIGUEUR",
                "2008-06-27",
                "2999-01-01",
                "<p>Texte A2.</p>",
                [(A2V1, "VIGUEUR", "2008-06-27", "2999-01-01")],
            ),
            chemin_article(LIVRE2): article_xml(
                LIVRE2,
                "L2111-1",
                "VIGUEUR",
                "2008-05-01",
                "2999-01-01",
                "<p>Livre II.</p>",
                [(LIVRE2, "VIGUEUR", "2008-05-01", "2999-01-01")],
                partie="Deuxième partie : Les relations collectives de travail",
                livre="Livre Ier : Les syndicats professionnels",
            ),
            chemin_article(AUTRE_CODE, "LEGITEXT000006070721"): article_xml(
                AUTRE_CODE,
                "1101",
                "VIGUEUR",
                "2016-10-01",
                "2999-01-01",
                "<p>Code civil.</p>",
                [(AUTRE_CODE, "VIGUEUR", "2016-10-01", "2999-01-01")],
                texte_id="LEGITEXT000006070721",
            ),
        },
        suppr=[],
    )


def _increment() -> bytes:
    versions_a1 = [
        (A1V1, "MODIFIE", "2008-06-27", "2027-01-01"),
        (A1V2, "VIGUEUR_DIFF", "2027-01-01", "2999-01-01"),
    ]
    return archive(
        {
            chemin_article(A1V1): article_xml(
                A1V1, "L1221-19", "MODIFIE", "2008-06-27", "2027-01-01", TEXTE_V1, versions_a1
            ),
            chemin_article(A1V2): article_xml(
                A1V2, "L1221-19", "VIGUEUR_DIFF", "2027-01-01", "2999-01-01", TEXTE_V2, versions_a1
            ),
            chemin_article(A2V1): article_xml(
                A2V1,
                "L1221-20",
                "ABROGE",
                "2008-06-27",
                "2026-11-27",
                "<p>Texte A2.</p>",
                [(A2V1, "ABROGE", "2008-06-27", "2026-11-27")],
            ),
            chemin_article(A4V1): article_xml(
                A4V1,
                "L1221-26",
                "VIGUEUR",
                "2026-11-27",
                "2999-01-01",
                "<p>Nouvel article.</p>",
                [(A4V1, "VIGUEUR", "2026-11-27", "2999-01-01")],
            ),
        },
        suppr=["LEGIARTI000000009999"],
    )


@pytest.fixture(autouse=True)
def date_du_jour_figee(monkeypatch):  # type: ignore[no-untyped-def]
    """Le job date ses écritures et choisit la version en vigueur avec ``utcnow()`` : la date
    est figée au lendemain de l'incrément d'exemple pour que les tests ne dépendent pas du
    jour où ils tournent (la v2 de L1221-19 entre en vigueur le 1er janvier 2027)."""
    from datetime import UTC, datetime

    monkeypatch.setattr("vli.corpus.job.utcnow", lambda: datetime(2026, 11, 28, 4, 0, tzinfo=UTC))


@pytest.fixture()
def source() -> SourceFactice:
    s = SourceFactice()
    s.ajouter(
        "Freemium_legi_global_20261101-000000.tar.gz", date(2026, 11, 1), _archive_complete(), True
    )
    s.ajouter("LEGI_20261127-213000.tar.gz", date(2026, 11, 27), _increment())
    return s


def test_chaine_complete(tmp_path: Path, source: SourceFactice):
    wh, st = InMemoryWarehouse(), StockageLocal(tmp_path)
    bilans = corpus_quotidien(wh, st, source)

    complet, inc = bilans
    assert complet.versions_perimetre == 2  # Livre II et autre code écartés
    assert complet.changements == []  # chargement initial : aucune alerte

    types = {c.article_id: c for c in inc.changements}
    assert {c.type for c in inc.changements} == {"MODIFICATION", "ABROGATION", "CREATION"}
    modif = types[A1V1]
    assert (modif.version_avant_id, modif.version_apres_id) == (A1V1, A1V2)
    assert modif.date_effet == date(2027, 1, 1)  # réforme à effet futur (F7)
    assert modif.diff_resume.startswith(
        "Rédaction modifiée : 7 mot(s) ajouté(s), 1 mot(s) supprimé(s)"
    )
    assert "+La période d'essai du salarié a une durée maximale de trois mois." in modif.diff_unifie
    assert types[A2V1].type == "ABROGATION" and types[A2V1].date_effet == date(2026, 11, 27)
    assert types[A4V1].type == "CREATION"

    assert len(wh.select("marts.changement_article")) == 3
    dim = {r["article_id"]: r for r in wh.select("marts.dim_article")}
    assert dim[A1V1]["version_courante_id"] == A1V1  # v2 pas encore en vigueur
    assert len(wh.select("raw.legi_increment")) == 2
    assert inc.suppressions == 1
    assert len(list(tmp_path.rglob("*.tar.gz"))) == 2


def test_rejeu_sans_doublon(tmp_path: Path, source: SourceFactice):
    wh, st = InMemoryWarehouse(), StockageLocal(tmp_path)
    corpus_quotidien(wh, st, source)
    avant = {t: len(r) for t, r in wh.tables.items() if t != "ops.pipeline_runs"}
    assert corpus_quotidien(wh, st, source) == []  # rien de nouveau à lister
    inc = source.livraisons[1][0]
    assert traiter_increment(wh, st, source, inc).deja_traite
    apres = {t: len(r) for t, r in wh.tables.items() if t != "ops.pipeline_runs"}
    assert avant == apres


class EntrepotQuiTombe(InMemoryWarehouse):
    """Tombe une fois sur la table indiquée."""

    def __init__(self, table: str):
        super().__init__()
        self.table_en_panne = table
        self.pannes = 1

    def upsert(self, table, rows, key, *, tenant_id=None):  # type: ignore[no-untyped-def]
        if table == self.table_en_panne and self.pannes:
            self.pannes -= 1
            raise RuntimeError("panne BigQuery")
        return super().upsert(table, rows, key, tenant_id=tenant_id)


@pytest.mark.parametrize(
    "table", ["marts.changement_article", "staging.article_version", "marts.dim_article"]
)
def test_lot_en_echec_repris_sans_doublon(tmp_path: Path, source: SourceFactice, table: str):
    wh, st = EntrepotQuiTombe(table), StockageLocal(tmp_path)
    with pytest.raises(RuntimeError, match="panne"):
        corpus_quotidien(wh, st, source)
    corpus_quotidien(wh, st, source)
    statuts = [r["statut"] for r in wh.select("ops.pipeline_runs")]
    assert statuts.count("ECHEC") == 1 and statuts.count("SUCCES") == 2
    assert len(wh.select("marts.changement_article")) == 3
    assert len(wh.select("raw.legi_article_version")) == 6


def test_dry_run_n_ecrit_rien(tmp_path: Path, source: SourceFactice):
    wh, st = InMemoryWarehouse(), StockageLocal(tmp_path / "brut")
    bilans = corpus_quotidien(wh, st, source, dry_run=True)
    assert bilans[0].versions_perimetre == 2
    assert not (tmp_path / "brut").exists()
    assert set(wh.tables) == {"ops.pipeline_runs"}


def test_stockage_brut_immuable(tmp_path: Path):
    st = StockageLocal(tmp_path)
    st.ecrire("legi/a.tar.gz", b"x")
    st.ecrire("legi/a.tar.gz", b"x")  # rejeu identique accepté
    with pytest.raises(ObjetDejaPresent):
        st.ecrire("legi/a.tar.gz", b"y")
    with pytest.raises(ValueError):
        st.ecrire("../evasion", b"x")


def test_lecture_article_et_perimetre():
    v = lire_article(
        article_xml(
            A1V2,
            "L1221-19",
            "VIGUEUR",
            "2027-01-01",
            "2999-01-01",
            TEXTE_V2,
            [
                (A1V1, "MODIFIE", "2008-06-27", "2027-01-01"),
                (A1V2, "VIGUEUR", "2027-01-01", "2999-01-01"),
            ],
        )
    )
    assert v is not None
    assert v.article_id == A1V1 and v.version_id == A1V2
    assert v.date_fin is None and v.date_debut == date(2027, 1, 1)
    assert v.texte_id == CT and v.livre and v.livre.startswith("Livre Ier")
    assert dans_perimetre(v)
    assert v.texte.splitlines()[1] == "Elle peut être renouvelée une fois."


def _article_dans(partie: str, livre: str):  # type: ignore[no-untyped-def]
    v = lire_article(
        article_xml(
            A4V1,
            "L1",
            "VIGUEUR",
            "2020-01-01",
            "2999-01-01",
            "x",
            [(A4V1, "VIGUEUR", "2020-01-01", "2999-01-01")],
            partie=partie,
            livre=livre,
        )
    )
    assert v is not None
    return v


def test_perimetre_premiere_partie():
    # Périmètre validé : toute la Première partie (« Les relations individuelles de travail »).
    # Chaque partie du Code du travail a son propre « Livre Ier » : seule la première compte.
    assert dans_perimetre(
        _article_dans("Première partie : Les relations individuelles", "Livre Ier : X")
    )
    assert dans_perimetre(_article_dans("Première partie : X", "Livre II : Le contrat de travail"))
    assert dans_perimetre(_article_dans("PREMIÈRE PARTIE : X", "LIVRE Ier : X"))
    assert not dans_perimetre(_article_dans("Cinquième partie : L'emploi", "Livre Ier : X"))
    assert not dans_perimetre(_article_dans("Deuxième partie : X", "Livre II : X"))
    assert dans_perimetre(
        _article_dans("Première partie : X", "Livre Ier : X"),
        sections=("Première partie", "Livre Ier"),
    )
    assert not dans_perimetre(
        _article_dans("Première partie : X", "Livre II : X"),
        sections=("Première partie", "Livre Ier"),
    )


def test_version_mort_nee_ignoree():
    v1 = _article_dans("Première partie", "Livre Ier")
    mort = lire_article(
        article_xml(
            "LEGIARTI000000000021",
            "L1",
            "MODIFIE_MORT_NE",
            "2021-01-01",
            "2999-01-01",
            "y",
            [
                (A4V1, "VIGUEUR", "2020-01-01", "2999-01-01"),
                ("LEGIARTI000000000021", "MODIFIE_MORT_NE", "2021-01-01", "2999-01-01"),
            ],
        )
    )
    assert mort is not None
    assert detecter({v1.version_id: v1}, [mort], date(2026, 1, 1)) == []


def test_xml_malveillant_refuse():
    bombe = (
        b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
        b"<ARTICLE>&b;</ARTICLE>"
    )
    with pytest.raises(Exception):  # noqa: B017
        lire_article(bombe)


def test_texte_brut():
    assert texte_brut("<p>A&#160;&amp; B</p><p>C<br/>D</p>") == "A & B\nC\nD"


def test_differentiel_valeurs_chiffrees():
    resume, _ = differentiel("préavis de 1 mois et 300 €", "préavis de 2 mois et 300 €")
    assert "1 mois" in resume and "2 mois" in resume
    assert differentiel("même", "même")[0].startswith("Texte inchangé")


def test_detection_ignoree_sur_archive_complete():
    v = lire_article(
        article_xml(
            A4V1,
            "L1",
            "VIGUEUR",
            "2020-01-01",
            "2999-01-01",
            "x",
            [(A4V1, "VIGUEUR", "2020-01-01", "2999-01-01")],
        )
    )
    assert v is not None
    assert detecter({}, [v], date(2026, 1, 1), complet=True) == []
    assert [c.type for c in detecter({}, [v], date(2026, 1, 1))] == ["CREATION"]


def test_listage_index_dila():
    index = (
        '<a href="Freemium_legi_global_20250713-140000.tar.gz">x</a>'
        '<a href="LEGI_20250713-100000.tar.gz">x</a>'  # avant l'archive complète : déjà inclus
        '<a href="LEGI_20250713-213000.tar.gz">x</a>'  # même jour, après : à traiter
        '<a href="LEGI_20250714-213000.tar.gz">x</a><a href="LEGI_20250712-213000.tar.gz">x</a>'
        '<a href="LEGI_20251127-213000.tar.gz">x</a><a href="LEGI_20251127-230000.tar.gz">x</a>'
    )
    base = "https://echanges.dila.gouv.fr/OPENDATA/LEGI/"
    initial = lister_depuis_index(index, base, None)
    assert [i.nom for i in initial] == [
        "Freemium_legi_global_20250713-140000.tar.gz",
        "LEGI_20250713-213000.tar.gz",
        "LEGI_20250714-213000.tar.gz",
        "LEGI_20251127-213000.tar.gz",
        "LEGI_20251127-230000.tar.gz",
    ]
    assert initial[0].complet
    # Avec état : le jour du dernier lot est inclus, pour ne jamais perdre un 2e lot du jour.
    suite = lister_depuis_index(index, base, date(2025, 11, 27))
    assert [i.nom for i in suite] == ["LEGI_20251127-213000.tar.gz", "LEGI_20251127-230000.tar.gz"]


def test_second_lot_du_meme_jour_traite(tmp_path: Path, source: SourceFactice):
    wh, st = InMemoryWarehouse(), StockageLocal(tmp_path)
    corpus_quotidien(wh, st, source)
    tard = archive(
        {
            chemin_article(LIVRE2): article_xml(
                "LEGIARTI000000000050",
                "L1111-9",
                "VIGUEUR",
                "2026-11-27",
                "2999-01-01",
                "<p>x</p>",
                [("LEGIARTI000000000050", "VIGUEUR", "2026-11-27", "2999-01-01")],
            )
        }
    )
    source.ajouter("LEGI_20261127-235900.tar.gz", date(2026, 11, 27), tard)
    telechargements = source.telechargements
    bilans = corpus_quotidien(wh, st, source)
    assert [b.increment for b in bilans] == ["LEGI_20261127-235900.tar.gz"]
    assert [c.type for c in bilans[0].changements] == ["CREATION"]
    assert (
        source.telechargements == telechargements + 1
    )  # le lot déjà traité n'est pas retéléchargé


def test_cli_dry_run_avant_ou_apres_la_commande(monkeypatch):
    from vli import cli

    vus = []
    monkeypatch.setattr(cli, "corpus_quotidien", lambda a: vus.append(a.dry_run) or 0)
    for argv in (
        ["corpus", "quotidien", "--dry-run"],
        ["--dry-run", "corpus", "quotidien"],
        ["corpus", "quotidien"],
    ):
        cli.main(argv)
    assert vus == [True, True, False]


def test_corrections_en_place():
    from vli.corpus.changements import corrections_en_place

    versions = [(A1V1, "VIGUEUR", "2008-06-27", "2999-01-01")]

    def v(texte):
        x = lire_article(
            article_xml(A1V1, "L1221-19", "VIGUEUR", "2008-06-27", "2999-01-01", texte, versions)
        )
        assert x is not None
        return x

    etat = {A1V1: v("<p>Le 1 er alinéa s'applique conformément à l' article L. 1221-1 .</p>")}
    # Cas observé sur la base LEGI : correction typographique, ignorée.
    assert (
        corrections_en_place(
            etat, [v("<p>Le 1er alinéa s'applique conformément à l'article L. 1221-1.</p>")]
        )
        == []
    )
    # Mots modifiés sans nouvelle version : signalé pour revue.
    (c,) = corrections_en_place(
        etat, [v("<p>Le 2e alinéa s'applique conformément à l'article L. 1221-1.</p>")]
    )
    assert c.num == "L1221-19" and "2e alinéa" in c.diff_unifie


class EntrepotTypesBigQuery(InMemoryWarehouse):
    """Comme BigQuery : les colonnes DATE sont relues sous forme d'objets ``date``."""

    COLONNES_DATE = ("date_publication", "date_debut", "date_fin", "date_effet")

    def select(self, table, where=None, *, tenant_id=None):  # type: ignore[no-untyped-def]
        lignes = super().select(table, where, tenant_id=tenant_id)
        for r in lignes:
            for c in self.COLONNES_DATE:
                if isinstance(r.get(c), str):
                    r[c] = date.fromisoformat(r[c])
        return lignes


def test_dates_relues_comme_bigquery(tmp_path: Path, source: SourceFactice):
    wh, st = EntrepotTypesBigQuery(), StockageLocal(tmp_path)
    bilans = corpus_quotidien(wh, st, source)
    assert len(bilans) == 2 and bilans[1].changements  # l'état relu sert à la détection
    # Exécution suivante : la dernière date traitée est relue sans erreur.
    assert corpus_quotidien(wh, st, source) == []


def test_reforme_differee_devient_courante_a_sa_date_d_effet(tmp_path: Path, source: SourceFactice):
    from vli.corpus.job import actualiser_versions_courantes

    wh, st = InMemoryWarehouse(), StockageLocal(tmp_path)
    corpus_quotidien(wh, st, source)
    assert actualiser_versions_courantes(wh, "2026-12-31T23:00:00+00:00") == 0  # pas encore
    # Le 1er janvier, sans nouvelle livraison de la DILA, la v2 devient la version courante.
    assert actualiser_versions_courantes(wh, "2027-01-01T04:00:00+00:00") == 1
    dim = {r["article_id"]: r for r in wh.select("marts.dim_article")}
    assert dim[A1V1]["version_courante_id"] == A1V2
    assert actualiser_versions_courantes(wh, "2027-01-02T04:00:00+00:00") == 0  # idempotent


def test_correction_en_place_signalee_par_le_job(tmp_path: Path, source: SourceFactice):
    wh, st = InMemoryWarehouse(), StockageLocal(tmp_path)
    corpus_quotidien(wh, st, source)
    corrige = archive(
        {
            chemin_article(A2V1): article_xml(
                A2V1,
                "L1221-20",
                "ABROGE",
                "2008-06-27",
                "2026-11-27",
                "<p>Texte A2 corrigé.</p>",
                [(A2V1, "ABROGE", "2008-06-27", "2026-11-27")],
            )
        }
    )
    source.ajouter("LEGI_20261128-213000.tar.gz", date(2026, 11, 28), corrige)
    (bilan,) = corpus_quotidien(wh, st, source)
    assert [c.version_id for c in bilan.corrections] == [A2V1]
    assert bilan.changements == []
