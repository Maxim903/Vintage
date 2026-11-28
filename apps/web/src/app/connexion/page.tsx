import { FormulaireConnexion } from "./FormulaireConnexion";

export default async function Connexion({
  searchParams,
}: {
  searchParams: Promise<{ erreur?: string }>;
}) {
  const { erreur } = await searchParams;
  return (
    <main className="mx-auto mt-24 max-w-sm space-y-6 p-6">
      <h1 className="text-2xl font-semibold">Connexion</h1>
      {erreur === "lien" && (
        <p role="alert" className="rounded bg-red-50 p-3 text-sm text-red-900">
          Ce lien de connexion n&apos;est plus valable (déjà utilisé ou expiré). Demandez-en un nouveau.
        </p>
      )}
      <FormulaireConnexion />
    </main>
  );
}
