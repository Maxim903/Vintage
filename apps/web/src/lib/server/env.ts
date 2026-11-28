import "server-only";
import { z } from "zod";

/** Variables d'environnement serveur, validées au premier accès. */
const schema = z.object({
  GCP_PROJECT: z.string().min(6),
  NEXT_PUBLIC_SUPABASE_URL: z.url(),
  NEXT_PUBLIC_SUPABASE_ANON_KEY: z.string().min(20),
  SUPABASE_SERVICE_ROLE_KEY: z.string().min(20).optional(),
  STRIPE_SECRET_KEY: z.string().startsWith("sk_").optional(),
  STRIPE_WEBHOOK_SECRET: z.string().startsWith("whsec_").optional(),
  STRIPE_PRIX_VEILLE: z.string().startsWith("price_").optional(),
  URL_APP: z.url().optional(),
  GOOGLE_OAUTH_CLIENT_ID: z.string().endsWith(".apps.googleusercontent.com").optional(),
  GOOGLE_OAUTH_CLIENT_SECRET: z.string().min(10).optional(),
  KMS_CLE_JETONS: z.string().startsWith("projects/").optional(),
  SECRET_COOKIE: z.string().min(32).optional(),
});

/** Secret ou réglage pas encore renseigné : la fonctionnalité concernée est indisponible. */
export class ConfigurationManquante extends Error {}

/** Valeur obligatoire pour une fonctionnalité donnée (erreur explicite si absente). */
export function exiger<K extends keyof z.infer<typeof schema>>(cle: K): NonNullable<z.infer<typeof schema>[K]> {
  const v = envServeur()[cle];
  if (v === undefined || v === null || v === "") {
    throw new ConfigurationManquante(`Configuration manquante : ${String(cle)}`);
  }
  return v as NonNullable<z.infer<typeof schema>[K]>;
}

/** Valeur provisoire déposée par Terraform tant que le vrai secret n'est pas renseigné. */
export const VALEUR_PROVISOIRE = "a-renseigner";

function sansProvisoires(env: NodeJS.ProcessEnv): Record<string, string | undefined> {
  const out: Record<string, string | undefined> = {};
  for (const [k, v] of Object.entries(env)) out[k] = v === VALEUR_PROVISOIRE || v === "" ? undefined : v;
  return out;
}

let cache: z.infer<typeof schema> | null = null;

export function envServeur(): z.infer<typeof schema> {
  cache ??= schema.parse(sansProvisoires(process.env));
  return cache;
}
