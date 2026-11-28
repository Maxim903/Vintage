import { redirect } from "next/navigation";
import { dateFr } from "@/lib/alertes";
import { abonnementDuSite, ACTIFS, LIBELLES_ABONNEMENT, MESSAGES_GSC, type DonneesCompte } from "@/lib/compte";
import { modeDemo } from "@/lib/server/demo";
import { supabaseServeur } from "@/lib/server/supabase";
import { tenantCourant } from "@/lib/server/tenant";
import { demarrerAbonnement, ouvrirPortail, revoquerSearchConsole, supprimerSite } from "./actions";
import { FormulaireSite } from "./FormulaireSite";

export const dynamic = "force-dynamic";

const euros = (n: number) =>
  Number(n).toLocaleString("fr-FR", { style: "currency", currency: "EUR" });

const DEMO: DonneesCompte = {
  sites: [
    { id: "11111111-1111-4111-8111-111111111111", url_racine: "https://exemple-juridique.fr", sitemap_url: "https://exemple-juridique.fr/sitemap.xml", dernier_crawl_le: "2026-11-23T03:00:00Z" },
  ],
  abonnements: [{ site_id: "11111111-1111-4111-8111-111111111111", statut: "active", fin_periode: "2026-12-28T00:00:00Z", annule_fin_periode: false }],
  quotas: { sites_max: 1, pages_max: 2000, budget_llm_eur_mois: 20 },
  sitesAutorises: 1,
  consommation: { pages_suivies: 412, cout_llm_eur: 3.18 },
  searchConsole: [
    { id: "22222222-2222-4222-8222-222222222222", site_id: "11111111-1111-4111-8111-111111111111", propriete_gsc: "sc-domain:exemple-juridique.fr", connecte_le: "2026-11-20T10:00:00Z", revoque_le: null },
  ],
};

async function charger(tenantId: string): Promise<DonneesCompte> {
  if (modeDemo()) return DEMO;
  const sb = await supabaseServeur(); // toutes les lectures passent par la RLS
  const mois = new Date().toISOString().slice(0, 7) + "-01";
  const [sites, abonnements, quotas, autorises, conso, gsc] = await Promise.all([
    sb.from("sites").select("id, url_racine, sitemap_url, dernier_crawl_le").eq("tenant_id", tenantId).order("cree_le"),
    sb.from("abonnements").select("site_id, statut, fin_periode, annule_fin_periode").eq("tenant_id", tenantId),
    sb.from("quotas").select("sites_max, pages_max, budget_llm_eur_mois").eq("tenant_id", tenantId).maybeSingle(),
    sb.rpc("sites_autorises", { t: tenantId }),
    sb.from("consommation").select("pages_suivies, cout_llm_eur").eq("tenant_id", tenantId).eq("mois", mois).maybeSingle(),
    sb.from("connexions_search_console").select("id, site_id, propriete_gsc, connecte_le, revoque_le").eq("tenant_id", tenantId),
  ]);
  return {
    sites: sites.data ?? [],
    abonnements: abonnements.data ?? [],
    quotas: quotas.data ?? null,
    sitesAutorises: Number(autorises.data ?? 0),
    consommation: conso.data ?? null,
    searchConsole: gsc.data ?? [],
  };
}

export default async function Compte({
  searchParams,
}: {
  searchParams: Promise<{ abonnement?: string; gsc?: string; service?: string; portail?: string }>;
}) {
  const ctx = await tenantCourant();
  if (!ctx) redirect("/connexion");
  const { abonnement, gsc, service, portail } = await searchParams;
  const messageGsc = gsc ? MESSAGES_GSC[gsc] : undefined;
  let d: DonneesCompte;
  try {
    d = await charger(ctx.tenantId);
  } catch {
    return <p role="alert">Les informations du compte n&apos;ont pas pu être chargées.</p>;
  }
  const proprietaire = ctx.role === "proprietaire";

  return (
    <div className="space-y-8">
      <h1 className="text-2xl font-semibold">Compte</h1>
      {service === "indisponible" && (
        <p role="status" className="rounded bg-amber-50 p-3 text-amber-900">
          Cette fonction n&apos;est pas encore activée sur cet environnement (configuration en cours).
        </p>
      )}
      {portail === "aucun" && (
        <p role="status" className="rounded bg-slate-100 p-3">
          Aucun abonnement pour l&apos;instant : abonnez d&apos;abord un site ci-dessous.
        </p>
      )}
      {service === "erreur" && (
        <p role="alert" className="rounded bg-red-50 p-3 text-red-900">
          Une erreur est survenue. Réessayez dans quelques instants.
        </p>
      )}
      {abonnement === "ok" && (
        <p role="status" className="rounded bg-green-50 p-3 text-green-900">
          Paiement confirmé. L&apos;abonnement apparaît ici dès que Stripe nous l&apos;a notifié.
        </p>
      )}
      {abonnement === "deja" && (
        <p role="status" className="rounded bg-slate-100 p-3">Ce site est déjà abonné : aucun nouveau paiement n&apos;a été lancé.</p>
      )}
      {abonnement === "annule" && (
        <p role="status" className="rounded bg-slate-100 p-3">Paiement annulé : aucun abonnement créé.</p>
      )}

      <section aria-labelledby="t-sites" className="space-y-3">
        <h2 id="t-sites" className="text-lg font-semibold">Sites suivis</h2>
        <p className="text-sm text-slate-600">
          Un abonnement par site. Nous lisons uniquement les pages listées dans votre sitemap, en
          respectant votre robots.txt, au plus une page par seconde.
        </p>
        {d.sites.length === 0 ? (
          <p className="rounded border border-dashed border-slate-300 p-4 text-slate-600">Aucun site pour le moment.</p>
        ) : (
          <ul className="divide-y divide-slate-100 rounded border border-slate-200">
            {d.sites.map((s) => {
              const a = abonnementDuSite(s, d.abonnements);
              const actif = !!a && ACTIFS.has(a.statut);
              return (
                <li key={s.id} className="flex flex-wrap items-center gap-3 p-3">
                  <div className="min-w-0 flex-1">
                    <p className="font-medium">{s.url_racine}</p>
                    <p className="text-sm text-slate-600">
                      Dernière lecture : {s.dernier_crawl_le ? dateFr(s.dernier_crawl_le) : "jamais"} —
                      Abonnement : {a ? LIBELLES_ABONNEMENT[a.statut] ?? a.statut : "aucun"}
                      {a?.fin_periode && actif ? `, ${a.annule_fin_periode ? "se termine" : "renouvelé"} le ${dateFr(a.fin_periode)}` : ""}
                    </p>
                  </div>
                  {!actif && (
                    <form action={demarrerAbonnement}>
                      <input type="hidden" name="site_id" value={s.id} />
                      <button className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white">S&apos;abonner</button>
                    </form>
                  )}
                  {!actif && proprietaire && (
                    <form action={supprimerSite}>
                      <input type="hidden" name="site_id" value={s.id} />
                      <button className="rounded px-3 py-1.5 text-sm ring-1 ring-slate-300">Retirer</button>
                    </form>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        <FormulaireSite />
      </section>

      <section aria-labelledby="t-connexions" className="space-y-3">
        <h2 id="t-connexions" className="text-lg font-semibold">Connexions</h2>
        <p className="text-sm text-slate-600">
          Google Search Console, en <strong>lecture seule</strong> : nous lisons les clics et
          impressions par page pour classer les alertes par trafic réel. Le jeton est chiffré et
          vous pouvez révoquer l&apos;accès à tout moment.
        </p>
        {messageGsc && (
          <p role="status" className={`rounded p-3 text-sm ${messageGsc.erreur ? "bg-red-50 text-red-900" : "bg-green-50 text-green-900"}`}>
            {messageGsc.texte}
          </p>
        )}
        {d.sites.length === 0 ? (
          <p className="text-sm text-slate-500">Ajoutez d&apos;abord un site.</p>
        ) : (
          <ul className="divide-y divide-slate-100 rounded border border-slate-200">
            {d.sites.map((s) => {
              const c = d.searchConsole.find((x) => x.site_id === s.id && !x.revoque_le);
              return (
                <li key={s.id} className="flex flex-wrap items-center gap-3 p-3">
                  <div className="min-w-0 flex-1">
                    <p className="font-medium">{s.url_racine}</p>
                    <p className="text-sm text-slate-600">
                      {c ? `Connectée à ${c.propriete_gsc} depuis le ${dateFr(c.connecte_le)}` : "Non connectée : les alertes sont classées par score de rattachement."}
                    </p>
                  </div>
                  {proprietaire &&
                    (c ? (
                      <form action={revoquerSearchConsole}>
                        <input type="hidden" name="connexion_id" value={c.id} />
                        <button className="rounded px-3 py-1.5 text-sm ring-1 ring-red-300 text-red-800">Révoquer l&apos;accès</button>
                      </form>
                    ) : (
                      <a href={`/api/search-console/connexion?site_id=${s.id}`} className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white">
                        Connecter Search Console
                      </a>
                    ))}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section aria-labelledby="t-abonnement" className="space-y-2">
        <h2 id="t-abonnement" className="text-lg font-semibold">Abonnement et factures</h2>
        {proprietaire ? (
          <form action={ouvrirPortail}>
            <button className="rounded px-3 py-1.5 text-sm ring-1 ring-slate-300">
              Gérer l&apos;abonnement, le moyen de paiement et les factures
            </button>
          </form>
        ) : (
          <p className="text-sm text-slate-600">Réservé au propriétaire du compte.</p>
        )}
      </section>

      <section aria-labelledby="t-quotas" className="space-y-2">
        <h2 id="t-quotas" className="text-lg font-semibold">Quotas du mois</h2>
        <dl className="grid gap-3 sm:grid-cols-3">
          <div className="rounded border border-slate-200 p-3">
            <dt className="text-sm text-slate-600">Sites</dt>
            <dd className="text-xl tabular-nums">{d.sites.length} / {d.sitesAutorises}</dd>
          </div>
          <div className="rounded border border-slate-200 p-3">
            <dt className="text-sm text-slate-600">Pages suivies</dt>
            <dd className="text-xl tabular-nums">{d.consommation?.pages_suivies ?? 0} / {d.quotas?.pages_max ?? "—"}</dd>
          </div>
          <div className="rounded border border-slate-200 p-3">
            <dt className="text-sm text-slate-600">Analyse IA (budget mensuel)</dt>
            <dd className="text-xl tabular-nums">
              {euros(d.consommation?.cout_llm_eur ?? 0)} / {d.quotas ? euros(d.quotas.budget_llm_eur_mois) : "—"}
            </dd>
          </div>
        </dl>
      </section>
    </div>
  );
}
