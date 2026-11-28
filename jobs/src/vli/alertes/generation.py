"""Génération des alertes d'impact (F3, F4, F5) à partir des changements d'articles.

Une alerte relie un changement d'article à une page d'un client qui traite la version
antérieure de cet article. Règles :
- seuls les rattachements du contenu courant de la page comptent (même empreinte) ;
- les CREATION n'ont pas de version antérieure : aucune page ne peut être devenue inexacte ;
- une page déjà rattachée à la nouvelle version (recrawlée après le changement) n'est pas
  alertée ;
- priorité = rang par clics sur 90 jours (Search Console), à défaut par score ;
- ``a_verifier`` si le meilleur score de rattachement est sous le seuil de confiance ;
- l'alerte n'est créée qu'après l'écriture du changement et du rattachement (§11.1) :
  le job lit ces deux tables, il ne les devance jamais.
Identifiant déterministe : rejouer le job ne crée aucun doublon et ne réinitialise pas
le statut choisi par l'utilisateur (qui vit dans Supabase).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from vli.llm import SEUIL_CONFIANCE_DEFAUT
from vli.ops import utcnow
from vli.urls import cle_url
from vli.warehouse import Row, TenantScope, Warehouse

FENETRE_TRAFIC_JOURS = 90


def alerte_id(tenant_id: str, changement_id: str, page_url: str) -> str:
    return hashlib.sha256(f"{tenant_id}|{changement_id}|{page_url}".encode()).hexdigest()[:32]


@dataclass
class BilanAlertes:
    tenant_id: str
    changements_examines: int = 0
    nouvelles: list[Row] = field(default_factory=list)
    existantes: int = 0


def _pages_courantes(scope: TenantScope) -> dict[str, Row]:
    pages: dict[str, Row] = {}
    for p in scope.select("client.client_page"):
        if p.get("statut_http") not in (None, 200) or not p.get("contenu_sha256"):
            continue
        if p["page_url"] not in pages or str(p["vue_le"]) > str(pages[p["page_url"]]["vue_le"]):
            pages[p["page_url"]] = p
    return pages


def _clics_90j(scope: TenantScope, maintenant: datetime) -> dict[str, int]:
    debut = (maintenant.date() - timedelta(days=FENETRE_TRAFIC_JOURS)).replace(day=1)
    clics: dict[str, int] = {}
    for t in scope.select("client.client_trafic_page"):
        mois = t["mois"] if isinstance(t["mois"], date) else date.fromisoformat(str(t["mois"]))
        if mois >= debut:
            k = cle_url(t["page_url"])  # URL Search Console et URL du sitemap rapprochées
            clics[k] = clics.get(k, 0) + int(t["clics"])
    return clics


def generer_alertes(
    wh: Warehouse,
    tenant_id: str,
    changements: list[Row],
    *,
    seuil: float = SEUIL_CONFIANCE_DEFAUT,
    maintenant: datetime | None = None,
) -> BilanAlertes:
    now = maintenant or utcnow()
    scope = TenantScope(wh, tenant_id)
    bilan = BilanAlertes(tenant_id=tenant_id)
    pages = _pages_courantes(scope)
    liens = [
        r
        for r in scope.select("client.client_page_notion")
        if r["page_url"] in pages
        and r.get("contenu_sha256") == pages[r["page_url"]]["contenu_sha256"]
    ]
    existantes = {a["alerte_id"] for a in scope.select("client.client_alerte")}
    clics = _clics_90j(scope, now)

    candidates: dict[str, Row] = {}
    for c in changements:
        if c["type"] == "CREATION" or not c.get("version_avant_id"):
            continue
        bilan.changements_examines += 1
        par_page: dict[str, list[Row]] = {}
        for lien in liens:
            if lien["article_id"] == c["article_id"]:
                par_page.setdefault(lien["page_url"], []).append(lien)
        for url, ls in par_page.items():
            if c.get("version_apres_id") and any(
                lien["article_version_id"] == c["version_apres_id"] for lien in ls
            ):
                continue  # page déjà alignée sur la nouvelle version
            aid = alerte_id(tenant_id, c["changement_id"], url)
            if aid in existantes:
                bilan.existantes += 1
                continue
            score = max(float(lien["score_rattachement"]) for lien in ls)
            # F5 : valeurs retirées du texte que la page mentionne encore.
            presentes = set(pages[url].get("valeurs") or [])
            perimees = [v for v in (c.get("valeurs_retirees") or []) if v in presentes]
            candidates[aid] = {
                "alerte_id": aid,
                "site_id": pages[url]["site_id"],
                "changement_id": c["changement_id"],
                "article_id": c["article_id"],
                "page_url": url,
                "clics_90j": clics.get(cle_url(url)),
                "priorite": None,
                "statut": "A_TRAITER",
                "a_verifier": score < seuil,
                "score_rattachement": score,
                "date_effet": c.get("date_effet"),
                "cree_le": now.isoformat(),
                "email_envoye_le": None,
                "valeurs_perimees": perimees,
            }

    # Priorité : trafic d'abord (F4), puis score de rattachement.
    ordre = sorted(
        candidates.values(),
        key=lambda a: (-(a["clics_90j"] or 0), -a["score_rattachement"], a["page_url"]),
    )
    for rang, a in enumerate(ordre, start=1):
        a["priorite"] = rang
    if ordre:
        scope.upsert("client.client_alerte", ordre, key=("tenant_id", "alerte_id"))
    bilan.nouvelles = ordre
    return bilan
