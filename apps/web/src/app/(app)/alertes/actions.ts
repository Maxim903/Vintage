"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";
import { modeDemo } from "@/lib/server/demo";
import { supabaseServeur } from "@/lib/server/supabase";
import { tenantCourant } from "@/lib/server/tenant";

const schema = z.object({
  alerteId: z.string().regex(/^[0-9a-f]{32}$/),
  statut: z.enum(["A_TRAITER", "TRAITEE", "NON_PERTINENTE"]),
});

/** Change le statut d'une alerte. Le tenant vient de la session ; la RLS l'impose aussi. */
export async function changerStatut(formData: FormData): Promise<void> {
  const ctx = await tenantCourant();
  if (!ctx) throw new Error("Non authentifié");
  const { alerteId, statut } = schema.parse({
    alerteId: formData.get("alerteId"),
    statut: formData.get("statut"),
  });
  if (modeDemo()) return;
  const sb = await supabaseServeur();
  const { error } = await sb.from("alertes_statut").upsert(
    {
      tenant_id: ctx.tenantId,
      alerte_id: alerteId,
      statut,
      maj_par: ctx.userId,
      maj_le: new Date().toISOString(),
    },
    { onConflict: "tenant_id,alerte_id" },
  );
  if (error) throw new Error("Mise à jour du statut impossible");
  revalidatePath("/alertes");
  revalidatePath(`/alertes/${alerteId}`);
  revalidatePath("/cette-semaine");
}
