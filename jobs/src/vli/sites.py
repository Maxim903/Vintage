"""Sites suivis, lus dans Supabase (propriétaire de cette donnée) par le compte de synchronisation.

La clé « service role » est fournie par Secret Manager via la variable
``SUPABASE_SERVICE_ROLE_KEY`` ; elle n'est jamais journalisée.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from vli.config import requise
from vli.rgpd import TenantResilie


@dataclass(frozen=True)
class Site:
    id: str
    tenant_id: str
    url_racine: str
    sitemap_url: str
    pages_max: int = 2000
    budget_llm_eur_mois: float = 20.0


class DepotSites(Protocol):
    def sites_actifs(self) -> list[Site]: ...


@dataclass
class DepotSitesSupabase:
    url: str
    cle_service: str
    timeout_s: float = 30.0

    @classmethod
    def depuis_env(cls) -> DepotSitesSupabase:
        return cls(requise("SUPABASE_URL"), requise("SUPABASE_SERVICE_ROLE_KEY"))

    def _entetes(self) -> dict[str, str]:
        """Les clés « sb_secret_… » (nouveau format Supabase) ne sont pas des JWT : elles
        passent seulement dans l'en-tête ``apikey``. Les anciennes clés JWT vont aussi dans
        ``Authorization``."""
        entetes = {"apikey": self.cle_service}
        if not self.cle_service.startswith("sb_"):
            entetes["Authorization"] = f"Bearer {self.cle_service}"
        return entetes

    TAILLE_PAGE = 1000

    def _get(self, chemin: str, ordre: str) -> list[dict[str, object]]:
        """Toutes les lignes, page par page : Supabase plafonne chaque réponse (``max_rows``,
        1 000 par défaut) et tronquerait sans le dire une lecture d'un seul tenant.
        ``ordre`` (colonnes uniques) rend la pagination stable."""
        sep = "&" if "?" in chemin else "?"
        out: list[dict[str, object]] = []
        while True:
            page = self._get_page(
                f"{chemin}{sep}order={ordre}&limit={self.TAILLE_PAGE}&offset={len(out)}"
            )
            out.extend(page)
            # Arrêt sur une page vide : une page courte peut venir d'un plafond serveur
            # inférieur à TAILLE_PAGE.
            if not page:
                return out

    def _get_page(self, chemin: str) -> list[dict[str, object]]:
        if not self.url.startswith("https://"):
            raise ValueError("SUPABASE_URL doit être en https")
        req = urllib.request.Request(  # noqa: S310 (https vérifié)
            urllib.parse.urljoin(self.url, chemin),
            headers=self._entetes(),
        )
        with urllib.request.urlopen(req, timeout=self.timeout_s) as r:  # noqa: S310
            data: list[dict[str, object]] = json.loads(r.read())
        return data

    def _requete(self, methode: str, chemin: str) -> None:
        if not self.url.startswith("https://"):
            raise ValueError("SUPABASE_URL doit être en https")
        req = urllib.request.Request(  # noqa: S310 (https vérifié)
            urllib.parse.urljoin(self.url, chemin),
            method=methode,
            headers=self._entetes(),
        )
        with urllib.request.urlopen(req, timeout=self.timeout_s):  # noqa: S310
            pass

    # --- RGPD -----------------------------------------------------------------------------

    def tenants_resilies(self) -> list[TenantResilie]:
        return [
            TenantResilie(str(t["id"]), datetime.fromisoformat(str(t["resilie_le"])))
            for t in self._get("/rest/v1/tenants?statut=eq.resilie&select=id,resilie_le", "id")
            if t.get("resilie_le")
        ]

    def connexions_du_tenant(self, tenant_id: str) -> list[dict[str, str | None]]:
        tid = urllib.parse.quote(tenant_id)
        return [
            {k: None if v is None else str(v) for k, v in c.items()}
            for c in self._get(
                f"/rest/v1/connexions_search_console?tenant_id=eq.{tid}&revoque_le=is.null"
                "&select=id,secret_ref,compte_google",
                "id",
            )
        ]

    def comptes_google_actifs_hors(self, tenant_id: str) -> list[str | None]:
        tid = urllib.parse.quote(tenant_id)
        return [
            None if c.get("compte_google") is None else str(c["compte_google"])
            for c in self._get(
                f"/rest/v1/connexions_search_console?tenant_id=neq.{tid}&revoque_le=is.null"
                "&select=id,compte_google",
                "id",
            )
        ]

    def supprimer_tenant(self, tenant_id: str) -> None:
        """Suppression du tenant ; la cascade efface toutes ses données Supabase."""
        self._requete("DELETE", f"/rest/v1/tenants?id=eq.{urllib.parse.quote(tenant_id)}")

    def destinataires(self) -> dict[str, list[str]]:
        """Adresses des membres de chaque tenant actif (fonction réservée au rôle service)."""
        par_tenant: dict[str, list[str]] = {}
        for r in self._get("/rest/v1/rpc/destinataires_alertes", "tenant_id,email"):
            par_tenant.setdefault(str(r["tenant_id"]), []).append(str(r["email"]))
        return par_tenant

    def connexions_search_console(self) -> list[dict[str, object]]:
        return self._get(
            "/rest/v1/connexions_search_console?revoque_le=is.null"
            "&select=id,tenant_id,site_id,propriete_gsc,secret_ref",
            "id",
        )

    def statuts_alertes(self) -> list[dict[str, object]]:
        return self._get(
            "/rest/v1/alertes_statut?select=tenant_id,alerte_id,statut,maj_le",
            "tenant_id,alerte_id",
        )

    def sites_actifs(self) -> list[Site]:
        sites = self._get(
            "/rest/v1/sites?actif=eq.true&select=id,tenant_id,url_racine,sitemap_url,"
            "tenants!inner(statut)&tenants.statut=eq.actif",
            "id",
        )
        # Seuls les sites couverts par un abonnement en cours sont crawlés (un abonnement par site).
        payes = {
            str(a["site_id"])
            for a in self._get(
                "/rest/v1/abonnements?select=site_id&statut=in.(active,trialing,past_due)",
                "stripe_subscription_id",
            )
            if a.get("site_id")
        }
        sites = [s for s in sites if str(s["id"]) in payes]
        quotas = {
            str(q["tenant_id"]): q
            for q in self._get(
                "/rest/v1/quotas?select=tenant_id,pages_max,budget_llm_eur_mois", "tenant_id"
            )
        }
        out = []
        for s in sites:
            q = quotas.get(str(s["tenant_id"]), {})
            out.append(
                Site(
                    id=str(s["id"]),
                    tenant_id=str(s["tenant_id"]),
                    url_racine=str(s["url_racine"]),
                    sitemap_url=str(s["sitemap_url"]),
                    pages_max=int(str(q.get("pages_max", 2000))),
                    budget_llm_eur_mois=float(str(q.get("budget_llm_eur_mois", 20))),
                )
            )
        return out
