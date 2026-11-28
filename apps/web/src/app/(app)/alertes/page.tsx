import Link from "next/link";
import { redirect } from "next/navigation";
import { BadgeAVerifier, BadgeStatut } from "@/components/BadgeStatut";
import { MentionJuridique } from "@/components/MentionJuridique";
import {
  dateFr,
  estFuture,
  filtrer,
  LIBELLES_STATUT,
  LIBELLES_TYPE,
  STATUTS,
  type Statut,
} from "@/lib/alertes";
import { chargerAlertes } from "@/lib/server/donnees-alertes";
import { tenantCourant } from "@/lib/server/tenant";

export const dynamic = "force-dynamic";

const ONGLETS: (Statut | "TOUTES")[] = [...STATUTS, "TOUTES"];

export default async function Alertes({
  searchParams,
}: {
  searchParams: Promise<{ statut?: string }>;
}) {
  const ctx = await tenantCourant();
  if (!ctx) redirect("/connexion");
  const { statut: brut } = await searchParams;
  const statut = (ONGLETS as string[]).includes(brut ?? "") ? (brut as Statut | "TOUTES") : "A_TRAITER";

  let alertes;
  try {
    alertes = await chargerAlertes(ctx.tenantId);
  } catch {
    return (
      <section className="space-y-4">
        <h1 className="text-2xl font-semibold">Alertes d&apos;impact</h1>
        <p role="alert" className="text-red-700">
          Les alertes n&apos;ont pas pu être chargées. Réessayez dans quelques instants.
        </p>
      </section>
    );
  }
  const visibles = filtrer(alertes, statut);
  const compte = (s: Statut | "TOUTES") => filtrer(alertes, s).length;

  return (
    <section className="space-y-4">
      <h1 className="text-2xl font-semibold">Alertes d&apos;impact</h1>
      <p className="text-slate-600">
        Pages de vos sites qui traitent un article du Code du travail modifié ou abrogé, triées par
        trafic (clics des 90 derniers jours).
      </p>
      <MentionJuridique />

      <nav aria-label="Filtrer par statut" className="flex gap-2">
        {ONGLETS.map((s) => (
          <Link
            key={s}
            href={`/alertes?statut=${s}`}
            aria-current={s === statut ? "page" : undefined}
            className={`rounded px-3 py-1 text-sm ring-1 ring-slate-200 ${
              s === statut ? "bg-slate-900 text-white" : "hover:bg-slate-100"
            }`}
          >
            {s === "TOUTES" ? "Toutes" : LIBELLES_STATUT[s]} ({compte(s)})
          </Link>
        ))}
      </nav>

      {visibles.length === 0 ? (
        <p className="rounded border border-dashed border-slate-300 p-6 text-center text-slate-600">
          {alertes.length === 0
            ? "Aucune alerte : aucun article cité par vos pages n'a changé depuis leur dernière lecture."
            : "Aucune alerte avec ce statut."}
        </p>
      ) : (
        <table className="w-full text-left text-sm">
          <caption className="sr-only">Alertes d&apos;impact</caption>
          <thead className="border-b border-slate-200 text-slate-600">
            <tr>
              <th scope="col" className="py-2 pr-4">Page</th>
              <th scope="col" className="py-2 pr-4">Article</th>
              <th scope="col" className="py-2 pr-4">Date d&apos;effet</th>
              <th scope="col" className="py-2 pr-4 text-right">Clics 90 j</th>
              <th scope="col" className="py-2">Statut</th>
            </tr>
          </thead>
          <tbody>
            {visibles.map((a) => (
              <tr key={a.alerte_id} className="border-b border-slate-100 align-top">
                <td className="py-2 pr-4">
                  <Link href={`/alertes/${a.alerte_id}`} className="font-medium underline-offset-2 hover:underline">
                    {a.page_url}
                  </Link>
                  {a.a_verifier && (
                    <span className="ml-2">
                      <BadgeAVerifier />
                    </span>
                  )}
                  {!!a.valeurs_perimees?.length && (
                    <p className="text-xs text-red-800">
                      Mentionne encore : {a.valeurs_perimees.join(", ")}
                    </p>
                  )}
                </td>
                <td className="py-2 pr-4">
                  {a.changement?.num ?? a.article_id}{" "}
                  <span className="text-slate-600">
                    ({LIBELLES_TYPE[a.changement?.type ?? ""] ?? "Changé"})
                  </span>
                </td>
                <td className="py-2 pr-4">
                  {dateFr(a.date_effet)}
                  {estFuture(a.date_effet) && <span className="ml-1 text-xs text-slate-600">(à venir)</span>}
                </td>
                <td className="py-2 pr-4 text-right tabular-nums">
                  {a.clics_90j ?? <span title="Search Console non connectée">—</span>}
                </td>
                <td className="py-2">
                  <BadgeStatut statut={a.statut} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
