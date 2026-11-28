import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { BadgeAVerifier, BadgeStatut } from "@/components/BadgeStatut";
import { MentionJuridique } from "@/components/MentionJuridique";
import { dateFr, LIBELLES_STATUT, LIBELLES_TYPE, nombreFr, STATUTS } from "@/lib/alertes";
import { chargerAlertes, chargerVersions } from "@/lib/server/donnees-alertes";
import { tenantCourant } from "@/lib/server/tenant";
import { changerStatut } from "../actions";

export const dynamic = "force-dynamic";

export default async function DetailAlerte({ params }: { params: Promise<{ alerteId: string }> }) {
  const ctx = await tenantCourant();
  if (!ctx) redirect("/connexion");
  const { alerteId } = await params;
  if (!/^[0-9a-f]{32}$/.test(alerteId)) notFound();
  const [alerte] = await chargerAlertes(ctx.tenantId, { alerteId });
  if (!alerte) notFound(); // alerte inexistante ou d'un autre client : même réponse
  const c = alerte.changement;
  const versions = await chargerVersions([c?.version_avant_id ?? null, c?.version_apres_id ?? null]);
  const avant = c?.version_avant_id ? versions.get(c.version_avant_id) : undefined;
  const apres = c?.version_apres_id ? versions.get(c.version_apres_id) : undefined;

  return (
    <article className="space-y-6">
      <Link href="/alertes" className="text-sm underline">
        ← Toutes les alertes
      </Link>
      <header className="space-y-2">
        <h1 className="text-2xl font-semibold">
          Article {c?.num ?? alerte.article_id} : {LIBELLES_TYPE[c?.type ?? ""]?.toLowerCase() ?? "changé"}
        </h1>
        <p>
          Page concernée :{" "}
          <a href={alerte.page_url} className="underline" rel="noopener noreferrer" target="_blank">
            {alerte.page_url}
          </a>
        </p>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-sm sm:grid-cols-4">
          <dt className="text-slate-600">Date d&apos;effet</dt>
          <dd>{dateFr(c?.date_effet ?? alerte.date_effet)}</dd>
          <dt className="text-slate-600">Publication (base LEGI)</dt>
          <dd>{dateFr(c?.date_publication)}</dd>
          <dt className="text-slate-600">Clics 90 jours</dt>
          <dd>{alerte.clics_90j ?? "Search Console non connectée"}</dd>
          <dt className="text-slate-600">Statut</dt>
          <dd>
            <BadgeStatut statut={alerte.statut} />
          </dd>
        </dl>
        {alerte.a_verifier && (
          <p className="text-sm">
            <BadgeAVerifier /> Le rattachement de cette page à l&apos;article a un score de confiance de{" "}
            {nombreFr(alerte.score_rattachement ?? 0)} (seuil : 0,70). Vérifiez que la page traite bien
            cet article.
          </p>
        )}
      </header>

      <MentionJuridique />

      {!!alerte.valeurs_perimees?.length && (
        <p className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          Votre page mentionne encore {alerte.valeurs_perimees.map((v) => `« ${v} »`).join(", ")},
          valeur(s) qui ne figure(nt) plus dans la nouvelle rédaction de l&apos;article.
        </p>
      )}

      {c?.diff_resume && <p className="text-slate-700">{c.diff_resume}</p>}

      <section aria-label="Comparaison des versions" className="grid gap-4 md:grid-cols-2">
        <div className="rounded border border-slate-200 p-4">
          <h2 className="mb-2 font-semibold">
            Ancienne version{avant?.date_debut ? ` (depuis le ${dateFr(avant.date_debut)})` : ""}
          </h2>
          <p className="whitespace-pre-line text-sm">{avant?.texte ?? "—"}</p>
        </div>
        <div className="rounded border border-slate-200 p-4">
          <h2 className="mb-2 font-semibold">
            {c?.type === "ABROGATION"
              ? "Article abrogé"
              : `Nouvelle version${apres?.date_debut ? ` (à compter du ${dateFr(apres.date_debut)})` : ""}`}
          </h2>
          <p className="whitespace-pre-line text-sm">
            {c?.type === "ABROGATION" ? "Cet article n'est plus en vigueur à la date d'effet." : apres?.texte ?? "—"}
          </p>
        </div>
      </section>

      <form action={changerStatut} className="flex flex-wrap items-center gap-2">
        <input type="hidden" name="alerteId" value={alerte.alerte_id} />
        <span className="text-sm text-slate-600">Marquer comme :</span>
        {STATUTS.filter((s) => s !== alerte.statut).map((s) => (
          <button
            key={s}
            type="submit"
            name="statut"
            value={s}
            className="rounded px-3 py-1 text-sm ring-1 ring-slate-300 hover:bg-slate-100"
          >
            {LIBELLES_STATUT[s]}
          </button>
        ))}
      </form>

      <footer className="text-xs text-slate-500">
        Source : base LEGI, Direction de l&apos;information légale et administrative (DILA), Licence
        Ouverte Etalab 2.0. Identifiants : {c?.version_avant_id ?? "—"} → {c?.version_apres_id ?? "—"}.
      </footer>
    </article>
  );
}
