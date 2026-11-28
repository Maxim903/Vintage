import "server-only";
import { z } from "zod";

/** Variables d'environnement serveur, validées au premier accès. */
const schema = z.object({
  GCP_PROJECT: z.string().min(6),
  NEXT_PUBLIC_SUPABASE_URL: z.url(),
  NEXT_PUBLIC_SUPABASE_ANON_KEY: z.string().min(20),
  SUPABASE_SERVICE_ROLE_KEY: z.string().min(20).optional(),
});

let cache: z.infer<typeof schema> | null = null;

export function envServeur(): z.infer<typeof schema> {
  cache ??= schema.parse(process.env);
  return cache;
}
