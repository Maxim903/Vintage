import "server-only";
import { KeyManagementServiceClient } from "@google-cloud/kms";
import { SecretManagerServiceClient } from "@google-cloud/secret-manager";
import { exiger } from "./env";

/**
 * Coffre des jetons Search Console : le jeton de rafraîchissement est chiffré par Cloud KMS
 * (clé « jetons-oauth ») puis stocké dans Secret Manager, dans un secret propre à la
 * connexion (préfixe « gsc- »). Supabase ne conserve que la référence du secret.
 */
// Clients créés à la première utilisation (aucun appel réseau au chargement du module).
let _kms: KeyManagementServiceClient | null = null;
let _secrets: SecretManagerServiceClient | null = null;
const kms = () => (_kms ??= new KeyManagementServiceClient());
const secrets = () => (_secrets ??= new SecretManagerServiceClient());

export async function deposerJeton(connexionId: string, jeton: string): Promise<string> {
  const projet = exiger("GCP_PROJECT");
  const [chiffre] = await kms().encrypt({
    name: exiger("KMS_CLE_JETONS"),
    plaintext: Buffer.from(jeton, "utf8"),
    additionalAuthenticatedData: Buffer.from(connexionId), // lie le chiffré à sa connexion
  });
  const secretId = `gsc-${connexionId}`;
  const [secret] = await secrets().createSecret({
    parent: `projects/${projet}`,
    secretId,
    secret: {
      replication: { userManaged: { replicas: [{ location: "europe-west9" }] } },
      labels: { usage: "search-console" },
    },
  });
  await secrets().addSecretVersion({
    parent: secret.name!,
    payload: { data: Buffer.from(chiffre.ciphertext as Uint8Array) },
  });
  return secret.name!;
}

export async function lireJeton(reference: string, connexionId: string): Promise<string> {
  const [version] = await secrets().accessSecretVersion({ name: `${reference}/versions/latest` });
  const [clair] = await kms().decrypt({
    name: exiger("KMS_CLE_JETONS"),
    ciphertext: version.payload!.data as Uint8Array,
    additionalAuthenticatedData: Buffer.from(connexionId),
  });
  return Buffer.from(clair.plaintext as Uint8Array).toString("utf8");
}

/** Secret absent de Secret Manager (déjà supprimé) : code gRPC NOT_FOUND. */
export function secretIntrouvable(e: unknown): boolean {
  return typeof e === "object" && e !== null && (e as { code?: unknown }).code === 5;
}

export async function supprimerJeton(reference: string): Promise<void> {
  if (!reference.includes("/secrets/gsc-")) throw new Error("Référence de secret inattendue");
  await secrets().deleteSecret({ name: reference });
}
