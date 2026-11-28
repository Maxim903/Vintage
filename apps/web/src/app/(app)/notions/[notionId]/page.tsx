export default async function FicheNotion({ params }: { params: Promise<{ notionId: string }> }) {
  const { notionId } = await params;
  return (
    <section>
      <h1 className="mb-4 text-2xl font-semibold">Fiche notion</h1>
      <p className="text-slate-600">Notion {notionId} (en construction)</p>
    </section>
  );
}
