import { redirect } from "next/navigation";
import { tenantCourant, utilisateurConnecte } from "@/lib/server/tenant";
import { FormulaireBienvenue } from "./Formulaire";

export const dynamic = "force-dynamic";

export default async function Bienvenue() {
  const utilisateur = await utilisateurConnecte();
  if (!utilisateur) redirect("/connexion");
  if (await tenantCourant()) redirect("/cette-semaine");
  return (
    <main className="mx-auto mt-24 max-w-md space-y-6 p-6">
      <h1 className="text-2xl font-semibold">Bienvenue</h1>
      <p className="text-slate-600">
        Vous êtes connecté{utilisateur.email ? ` (${utilisateur.email})` : ""}. Créez l&apos;espace de
        votre organisation : vous pourrez ensuite ajouter vos sites et inviter vos collègues.
      </p>
      <FormulaireBienvenue />
      <p className="text-xs text-slate-500">Cet outil ne fournit aucun conseil juridique.</p>
    </main>
  );
}
