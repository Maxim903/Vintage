import Link from "next/link";
import { redirect } from "next/navigation";
import { BadgeAVerifier } from "@/components/BadgeStatut";
import { MentionJuridique } from "@/components/MentionJuridique";
import { dateFr, filtrer, LIBELLES_TYPE } from "@/lib/alertes";
import { chargerAlertes } from "@/lib/server/donnees-alertes";
import { tenantCourant } from "@/lib/server/tenant";

export const dynamic = "force-dynamic";

export default async function CetteSemaine() {
  const ctx = await tenantCourant();
  if (!ctx) redirect("/connexion");
  let alertes;
  try {
    alertes = await chargerAlertes(ctx.tenantId);
  } catch {
    return <p role="alert">Les données n&apos;ont pas pu être chargées.</p>;
  }
  const ouvertes = filtrer(alertes, "A_TRAITER");
  const ilYa7j = new Date(Date.now() - 7 * 86400_000).toISOString();
  const nouvelles = ouvertes.filter((a) => a.cree_le >= ilYa7j);

  return (
    <section className="space-y-6">
      <h1 className="text-2xl font-semibold">Cette semaine</h1>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="rounded border border-slate-200 p-4">
          <p className="text-3xl font-semibold tabular-nums">{ouvertes.length}</p>
          <p className="text-slate-600">alertes à traiter</p>
        </div>
        <div className="rounded border border-slate-200 p-4">
          <p className="text-3xl font-semibold tabular-nums">{nouvelles.length}</p>
          <p className="text-slate-600">nouvelles depuis 7 jours</p>
        </div>
      </div>
      <MentionJuridique />
      <h2 className="text-lg font-semibold">Les 10 pages à revoir en priorité</h2>
      {ouvertes.length === 0 ? (
        <p className="text-slate-600">Rien à traiter pour le moment.</p>
      ) : (
        <ol className="space-y-2">
          {ouvertes.slice(0, 10).map((a) => (
            <li key={a.alerte_id} className="rounded border border-slate-200 p-3">
              <Link href={`/alertes/${a.alerte_id}`} className="font-medium hover:underline">
                {a.page_url}
              </Link>{" "}
              {a.a_verifier && <BadgeAVerifier />}
              <p className="text-sm text-slate-600">
                Article {a.changement?.num ?? a.article_id} {LIBELLES_TYPE[a.changement?.type ?? ""]?.toLowerCase()}
                {a.date_effet ? `, effet le ${dateFr(a.date_effet)}` : ""}
                {a.clics_90j != null ? ` — ${a.clics_90j} clics / 90 j` : ""}
              </p>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
