import { notFound, redirect } from "next/navigation";
import { aplatir, dateFr, nombreFr } from "@/lib/alertes";
import {
  articlesDeLaNotion,
  ID_NOTION,
  LIBELLES_ETAT,
  pagesDeLaNotion,
  type Extraction,
  type LienPage,
  type VersionArticle,
} from "@/lib/notions";
import { lireClient, lireMarts } from "@/lib/server/bigquery";
import { DEMO_NOTION, modeDemo } from "@/lib/server/demo";
import { tenantCourant } from "@/lib/server/tenant";

export const dynamic = "force-dynamic";

async function charger(tenantId: string, notionId: string) {
  if (modeDemo()) return DEMO_NOTION;
  const [notion] = (await lireMarts("dim_notion", "notion_id", [notionId])).map((r) =>
    aplatir<{ notion_id: string; libelle: string; situation_de_vie: string | null }>(r),
  );
  if (!notion) return null;
  const extractions = (await lireMarts("fait_extraction", "notion_id", [notionId])).map((r) =>
    aplatir<Extraction>(r),
  );
  const versions = (
    await lireMarts("dim_article_version", "version_id", extractions.map((e) => e.article_version_id))
  ).map((r) => aplatir<VersionArticle>(r));
  const historique = (
    await lireMarts("dim_article_version", "article_id", [...new Set(versions.map((v) => v.article_id))])
  ).map((r) => aplatir<VersionArticle>(r));
  const liens = (
    await lireClient(tenantId, {
      table: "client_page_notion",
      colonnes: ["page_url", "article_id", "notion_id", "methode", "score_rattachement", "detecte_le"],
      limite: 5000,
    })
  ).map((r) => aplatir<LienPage>(r));
  return { notion, extractions, versions, historique, liens };
}

export default async function FicheNotion({ params }: { params: Promise<{ notionId: string }> }) {
  const ctx = await tenantCourant();
  if (!ctx) redirect("/connexion");
  const { notionId } = await params;
  if (!ID_NOTION.test(notionId)) notFound();
  const d = await charger(ctx.tenantId, notionId);
  if (!d) notFound();
  const articles = articlesDeLaNotion(d.extractions, d.versions, d.historique);
  const pages = pagesDeLaNotion(d.liens, notionId, articles.map((a) => a.article_id));

  return (
    <article className="space-y-8">
      <header>
        <p className="text-sm text-slate-600">Notion juridique</p>
        <h1 className="text-2xl font-semibold first-letter:uppercase">{d.notion.libelle}</h1>
        {d.notion.situation_de_vie && (
          <p className="text-slate-700">Situation de vie : {d.notion.situation_de_vie}</p>
        )}
      </header>

      <section aria-labelledby="t-articles" className="space-y-3">
        <h2 id="t-articles" className="text-lg font-semibold">Articles du Code du travail</h2>
        {articles.length === 0 ? (
          <p className="text-slate-600">Aucun article rattaché.</p>
        ) : (
          articles.map((a) => (
            <div key={a.article_id} className="space-y-2 rounded border border-slate-200 p-4">
              <h3 className="font-semibold">Article {a.num}</h3>
              {a.extraction && (
                <p className="text-xs text-slate-600" title="Probabilité, estimée par le modèle, que la notion soit bien traitée par cet article (0 à 1).">
                  Score de confiance de l&apos;extraction : {nombreFr(a.extraction.score_confiance)} —
                  calculé le {dateFr(a.extraction.extrait_le)} par {a.extraction.modele_llm} (prompt{" "}
                  {a.extraction.version_prompt})
                  {a.extraction.statut_validation === "A_REVOIR" ? " — en attente de relecture" : ""}
                </p>
              )}
              {a.enVigueur?.texte && <p className="whitespace-pre-line text-sm">{a.enVigueur.texte}</p>}
              <details className="text-sm">
                <summary className="cursor-pointer text-slate-700">Versions ({a.versions.length})</summary>
                <ul className="mt-2 space-y-1">
                  {a.versions.map((v) => (
                    <li key={v.version_id}>
                      {LIBELLES_ETAT[v.etat] ?? v.etat} — du {dateFr(v.date_debut)}
                      {v.date_fin ? ` au ${dateFr(v.date_fin)}` : ""}{" "}
                      <span className="text-slate-500">({v.version_id})</span>
                    </li>
                  ))}
                </ul>
              </details>
            </div>
          ))
        )}
      </section>

      <section aria-labelledby="t-pages" className="space-y-2">
        <h2 id="t-pages" className="text-lg font-semibold">Vos pages qui traitent cette notion</h2>
        {pages.length === 0 ? (
          <p className="text-slate-600">Aucune de vos pages ne traite cette notion pour le moment.</p>
        ) : (
          <ul className="divide-y divide-slate-100 rounded border border-slate-200">
            {pages.map((p) => (
              <li key={p.page_url} className="p-3 text-sm">
                <a href={p.page_url} className="font-medium underline-offset-2 hover:underline" target="_blank" rel="noopener noreferrer">
                  {p.page_url}
                </a>
                <p className="text-slate-600" title="Score de rattachement : 1,0 = article cité avec le nom du code ; 0,9 = article cité ; sinon, estimation du modèle.">
                  {p.methode === "CITATION_EXPLICITE" ? "Cite l'article" : "Rattachée par analyse du contenu"} —
                  score {nombreFr(p.score_rattachement)}, le {dateFr(p.detecte_le)}
                </p>
              </li>
            ))}
          </ul>
        )}
      </section>

      <footer className="text-xs text-slate-500">
        Source : base LEGI (DILA), Licence Ouverte Etalab 2.0. Cet outil ne fournit aucun conseil juridique.
      </footer>
    </article>
  );
}
