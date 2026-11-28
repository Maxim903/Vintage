import "server-only";
import { cookies } from "next/headers";
import { modeDemo, TENANT_DEMO } from "./demo";
import { supabaseServeur } from "./supabase";

export interface ContexteTenant {
  userId: string;
  tenantId: string;
  role: "proprietaire" | "membre";
}

/**
 * Résout le tenant courant à partir de la session Supabase.
 * Le tenant choisi (cookie) n'est accepté que si l'utilisateur en est membre :
 * la vérification passe par la table `membres`, protégée par la RLS.
 */
export async function tenantCourant(): Promise<ContexteTenant | null> {
  if (modeDemo()) return { userId: TENANT_DEMO, tenantId: TENANT_DEMO, role: "proprietaire" };
  const sb = await supabaseServeur();
  const {
    data: { user },
  } = await sb.auth.getUser();
  if (!user) return null;

  const { data: membres, error } = await sb
    .from("membres")
    .select("tenant_id, role")
    .eq("user_id", user.id);
  if (error || !membres?.length) return null;

  const choisi = (await cookies()).get("vli_tenant")?.value;
  const m = membres.find((x) => x.tenant_id === choisi) ?? membres[0];
  return { userId: user.id, tenantId: m.tenant_id, role: m.role };
}

/** Utilisateur connecté, avec ou sans organisation (pour l'écran « Bienvenue »). */
export async function utilisateurConnecte(): Promise<{ id: string; email: string | null } | null> {
  if (modeDemo()) return { id: TENANT_DEMO, email: "demo@exemple.fr" };
  const sb = await supabaseServeur();
  const {
    data: { user },
  } = await sb.auth.getUser();
  return user ? { id: user.id, email: user.email ?? null } : null;
}
