import json

import pytest
from pydantic import BaseModel, Field

from vli.costs import Budget, BudgetDepasse, PaidCallGuard
from vli.llm import LlmJsonTask, LlmSortieInvalide, executer_tache
from vli.providers.base import CallResult
from vli.providers.fake import FakeLlmProvider
from vli.warehouse import InMemoryWarehouse


class Sortie(BaseModel):
    notions: list[str]
    confiance: float = Field(ge=0, le=1)


TACHE = LlmJsonTask(
    prompt_id="test_notions",
    version_prompt="v1",
    systeme="Réponds en JSON.",
    gabarit="Texte : $texte",
    schema=Sortie,
)


def _guard(wh, dry_run=False, plafond=10.0, plafond_tenant=None):
    return PaidCallGuard(
        wh, Budget(plafond_lot_eur=plafond, plafond_tenant_mois_eur=plafond_tenant), "lot1", dry_run
    )


def test_appel_identique_jamais_paye_deux_fois():
    wh = InMemoryWarehouse()
    llm = FakeLlmProvider(lambda r: json.dumps({"notions": ["période d'essai"], "confiance": 0.9}))
    for _ in range(3):
        out = executer_tache(_guard(wh), llm, TACHE, {"texte": "L. 1221-19"}, tenant_id="A")
        assert out is not None and out.valeur.notions == ["période d'essai"]
    assert llm.appels == 1
    assert len(wh.select("ops.fait_cout_api")) == 1


def test_tracabilite_et_seuil_de_confiance():
    wh = InMemoryWarehouse()
    llm = FakeLlmProvider(lambda r: json.dumps({"notions": [], "confiance": 0.4}))
    out = executer_tache(_guard(wh), llm, TACHE, {"texte": "x"})
    assert out is not None
    assert (out.modele, out.prompt_id, out.version_prompt) == ("fake-model-1", "test_notions", "v1")
    assert out.genere_le is not None
    assert out.a_verifier is True


def test_sortie_invalide_relancee_puis_rejetee():
    wh = InMemoryWarehouse()
    llm = FakeLlmProvider(lambda r: "pas du json")
    with pytest.raises(LlmSortieInvalide):
        executer_tache(_guard(wh), llm, TACHE, {"texte": "x"})
    assert llm.appels == 2


def test_sortie_invalide_puis_valide():
    reponses = iter(['{"notions": "oops"}', '{"notions": ["a"], "confiance": 0.8}'])
    llm = FakeLlmProvider(lambda r: next(reponses))
    out = executer_tache(_guard(InMemoryWarehouse()), llm, TACHE, {"texte": "x"})
    assert out is not None and out.valeur.notions == ["a"]


def test_dry_run_estime_sans_appeler():
    wh = InMemoryWarehouse()
    llm = FakeLlmProvider(lambda r: "{}")
    guard = _guard(wh, dry_run=True)
    for t in ("a", "b", "c"):
        assert executer_tache(guard, llm, TACHE, {"texte": t}) is None
    assert llm.appels == 0
    assert guard.rapport.nb_appels == 3
    assert guard.rapport.cout_estime_eur > 0
    assert wh.select("ops.fait_cout_api") == []
    assert "Coût estimé" in guard.rapport.resume()


def test_plafond_du_lot():
    llm = FakeLlmProvider(lambda r: json.dumps({"notions": [], "confiance": 1}))
    with pytest.raises(BudgetDepasse):
        executer_tache(_guard(InMemoryWarehouse(), plafond=0.0), llm, TACHE, {"texte": "x"})
    assert llm.appels == 0


def test_plafond_mensuel_du_tenant():
    wh = InMemoryWarehouse()
    llm = FakeLlmProvider(lambda r: json.dumps({"notions": [], "confiance": 1}))
    executer_tache(
        _guard(wh, plafond_tenant=0.0001), llm, TACHE, {"texte": "x" * 50}, tenant_id="A"
    )
    with pytest.raises(BudgetDepasse):
        executer_tache(
            _guard(wh, plafond_tenant=0.0001), llm, TACHE, {"texte": "y" * 50}, tenant_id="A"
        )
    # un autre tenant n'est pas affecté
    executer_tache(
        _guard(wh, plafond_tenant=0.0001), llm, TACHE, {"texte": "z" * 50}, tenant_id="B"
    )


def test_reponse_invalide_non_mise_en_cache_et_reessayee_plus_tard():
    wh = InMemoryWarehouse()
    reponses = iter(["pas du json", "toujours pas", '{"notions": ["a"], "confiance": 0.9}'])
    llm = FakeLlmProvider(lambda r: next(reponses))
    with pytest.raises(LlmSortieInvalide):
        executer_tache(_guard(wh), llm, TACHE, {"texte": "x"})
    assert wh.select("ops.cache_appel") == []
    assert len(wh.select("ops.fait_cout_api")) == 2  # les appels rejetés restent payés et tracés
    out = executer_tache(_guard(wh), llm, TACHE, {"texte": "x"})  # reprise : nouvel appel
    assert out is not None and llm.appels == 3


class EntrepotSansJournal(InMemoryWarehouse):
    def insert_rows(self, table, rows, *, tenant_id=None):  # type: ignore[no-untyped-def]
        if table == "ops.fait_cout_api":
            raise RuntimeError("journal indisponible")
        return super().insert_rows(table, rows, tenant_id=tenant_id)


def test_cout_toujours_journalise_avant_la_mise_en_cache():
    wh = EntrepotSansJournal()
    llm = FakeLlmProvider(lambda r: json.dumps({"notions": [], "confiance": 1}))
    with pytest.raises(RuntimeError):
        executer_tache(_guard(wh), llm, TACHE, {"texte": "x"})
    assert wh.select("ops.cache_appel") == []  # pas de cache sans coût journalisé


def test_plafond_du_lot_suit_la_depense_reelle():
    class LlmSousEstime(FakeLlmProvider):
        def execute(self, req):  # type: ignore[no-untyped-def]
            r = super().execute(req)
            return CallResult(r.data, cout_eur=1.0, unites=r.unites, modele=r.modele)

    llm = LlmSousEstime(lambda r: json.dumps({"notions": [], "confiance": 1}))
    guard = _guard(InMemoryWarehouse(), plafond=1.5)
    executer_tache(guard, llm, TACHE, {"texte": "a"})
    assert guard.budget.depense_lot_eur == pytest.approx(1.0)
    executer_tache(guard, llm, TACHE, {"texte": "b"})  # l'estimation laisse passer cet appel
    assert guard.budget.depense_lot_eur == pytest.approx(2.0)  # mais la dépense réelle compte
    with pytest.raises(BudgetDepasse):
        executer_tache(guard, llm, TACHE, {"texte": "c"})
    assert llm.appels == 2


def test_cache_jamais_partage_entre_clients():
    wh = InMemoryWarehouse()
    llm = FakeLlmProvider(lambda r: json.dumps({"notions": ["période d'essai"], "confiance": 0.9}))
    for tenant in ("A", "B", "A"):
        executer_tache(_guard(wh), llm, TACHE, {"texte": "Même page reprise"}, tenant_id=tenant)
    assert llm.appels == 2  # un appel par client, le second passage de A vient du cache
    assert sorted(r["tenant_id"] for r in wh.select("ops.fait_cout_api")) == ["A", "B"]


def test_cle_du_corpus_partage_inchangee():
    import hashlib

    from vli.providers.base import PaidRequest, canonical_json

    # Sans tenant (corpus public), la clé ne change pas : le cache existant reste valable.
    r = PaidRequest("p", "op", {"x": 1})
    assert r.key() == hashlib.sha256(canonical_json(["p", "op", {"x": 1}]).encode()).hexdigest()
    assert r.key() != PaidRequest("p", "op", {"x": 1}, tenant_id="A").key()
