import Link from "next/link";
import { redirect } from "next/navigation";
import { aplatir } from "@/lib/alertes";
import { lireClient, lireMarts } from "@/lib/server/bigquery";
import { DEMO_NOTION, modeDemo } from "@/lib/server/demo";
import { tenantCourant } from "@/lib/server/tenant";

export const dynamic = "force-dynamic";

/** Notions juridiques traitées par les pages du client (rattachement par analyse du contenu). */
export default async function Notions() {
  const ctx = await tenantCourant();
  if (!ctx) redirect("/connexion");
  let notions: { notion_id: string; libelle: string; pages: number }[] = [];
  try {
    if (modeDemo()) {
      notions = [{ notion_id: DEMO_NOTION.notion.notion_id, libelle: DEMO_NOTION.notion.libelle, pages: 2 }];
    } else {
      const liens = (
        await lireClient(ctx.tenantId, {
          table: "client_page_notion",
          colonnes: ["page_url", "notion_id"],
          limite: 5000,
        })
      ).map((r) => aplatir<{ page_url: string; notion_id: string | null }>(r));
      const parNotion = new Map<string, Set<string>>();
      for (const l of liens) {
        if (l.notion_id) parNotion.set(l.notion_id, (parNotion.get(l.notion_id) ?? new Set()).add(l.page_url));
      }
      const libelles = (await lireMarts("dim_notion", "notion_id", [...parNotion.keys()])).map((r) =>
        aplatir<{ notion_id: string; libelle: string }>(r),
      );
      notions = libelles
        .map((n) => ({ ...n, pages: parNotion.get(n.notion_id)?.size ?? 0 }))
        .sort((a, b) => b.pages - a.pages || a.libelle.localeCompare(b.libelle));
    }
  } catch {
    return <p role="alert">Les notions n&apos;ont pas pu être chargées.</p>;
  }
  return (
    <section className="space-y-4">
      <h1 className="text-2xl font-semibold">Notions</h1>
      <p className="text-slate-600">Notions juridiques traitées par vos pages.</p>
      {notions.length === 0 ? (
        <p className="rounded border border-dashed border-slate-300 p-6 text-center text-slate-600">
          Aucune notion rattachée pour le moment : elles apparaissent après l&apos;analyse de vos pages.
        </p>
      ) : (
        <ul className="divide-y divide-slate-100 rounded border border-slate-200">
          {notions.map((n) => (
            <li key={n.notion_id} className="flex justify-between p-3">
              <Link href={`/notions/${n.notion_id}`} className="font-medium first-letter:uppercase hover:underline">
                {n.libelle}
              </Link>
              <span className="text-sm text-slate-600">{n.pages} page(s)</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
