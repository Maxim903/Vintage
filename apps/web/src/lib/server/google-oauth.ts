import "server-only";
import { exiger } from "./env";

/** Appels OAuth Google côté serveur (le secret client ne quitte jamais le serveur). */

export async function echangerCode(code: string, verifier: string, redirectUri: string) {
  const r = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      code,
      code_verifier: verifier,
      client_id: exiger("GOOGLE_OAUTH_CLIENT_ID"),
      client_secret: exiger("GOOGLE_OAUTH_CLIENT_SECRET"),
      redirect_uri: redirectUri,
      grant_type: "authorization_code",
    }),
  });
  if (!r.ok) throw new Error("Échange du code OAuth refusé");
  return (await r.json()) as {
    access_token: string;
    refresh_token?: string;
    scope?: string;
  };
}

export async function listerProprietes(accessToken: string) {
  const r = await fetch("https://www.googleapis.com/webmasters/v3/sites", {
    headers: { authorization: `Bearer ${accessToken}` },
  });
  if (!r.ok) throw new Error("Lecture des propriétés Search Console impossible");
  const data = (await r.json()) as { siteEntry?: { siteUrl: string; permissionLevel: string }[] };
  return data.siteEntry ?? [];
}

/** Révocation côté Google : le jeton devient inutilisable immédiatement. */
export async function revoquerChezGoogle(jeton: string): Promise<void> {
  await fetch("https://oauth2.googleapis.com/revoke", {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ token: jeton }),
  });
}
