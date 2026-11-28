/** Cookie signé (HMAC-SHA256) : contenu lisible côté serveur, non falsifiable par le client. */
import { createHmac, timingSafeEqual } from "node:crypto";

export function signer(valeur: unknown, secret: string): string {
  const corps = Buffer.from(JSON.stringify(valeur)).toString("base64url");
  const sig = createHmac("sha256", secret).update(corps).digest("base64url");
  return `${corps}.${sig}`;
}

export function lireSigne<T>(cookie: string | undefined, secret: string): T | null {
  if (!cookie) return null;
  const [corps, sig] = cookie.split(".");
  if (!corps || !sig) return null;
  const attendu = Buffer.from(createHmac("sha256", secret).update(corps).digest("base64url"));
  const recu = Buffer.from(sig);
  if (attendu.length !== recu.length || !timingSafeEqual(attendu, recu)) return null;
  try {
    return JSON.parse(Buffer.from(corps, "base64url").toString("utf8")) as T;
  } catch {
    return null;
  }
}
