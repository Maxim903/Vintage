"use server";

import { redirect } from "next/navigation";
import { z } from "zod";
import { supabaseServeur } from "@/lib/server/supabase";
import { tenantCourant, utilisateurConnecte } from "@/lib/server/tenant";

export type EtatBienvenue = { erreur?: string };

/** Première connexion : création de l'organisation (tenant) dont l'utilisateur est propriétaire. */
export async function creerOrganisation(_: EtatBienvenue, form: FormData): Promise<EtatBienvenue> {
  if (!(await utilisateurConnecte())) redirect("/connexion");
  if (await tenantCourant()) redirect("/cette-semaine"); // déjà membre : pas de doublon
  const nom = z
    .string()
    .trim()
    .min(2, "Indiquez le nom de votre organisation.")
    .max(200)
    .safeParse(form.get("nom"));
  if (!nom.success) return { erreur: nom.error.issues[0]?.message ?? "Nom invalide." };
  const sb = await supabaseServeur();
  // Fonction contrôlée en base : crée l'organisation, le rôle propriétaire et les quotas.
  const { error } = await sb.rpc("creer_tenant", { nom_tenant: nom.data });
  if (error) return { erreur: "La création a échoué. Réessayez dans quelques instants." };
  redirect("/compte");
}
