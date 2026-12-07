/**
 * Connexion Google Search Console (logique pure, testée).
 *
 * - Portée unique et en lecture seule : webmasters.readonly.
 * - PKCE (S256) + paramètre « state » aléatoire, vérifié au retour et lié au site et au
 *   tenant : empêche qu'une connexion soit détournée vers un autre compte (CSRF).
 */
import { createHash, randomBytes, timingSafeEqual } from "node:crypto";

export const COOKIE_GSC = "vli_gsc";
export const PORTEE_LECTURE_SEULE = "https://www.googleapis.com/auth/webmasters.readonly";
/**
 * Identité OpenID seule (identifiant opaque du compte Google, sans e-mail ni profil) : elle
 * permet de savoir si deux connexions partagent la même autorisation Google, que la
 * révocation d'un jeton couperait en entier. Aucun accès supplémentaire aux données.
 */
export const PORTEE_IDENTITE = "openid";
const URL_AUTORISATION = "https://accounts.google.com/o/oauth2/v2/auth";

const b64url = (b: Buffer) => b.toString("base64url");

export interface DemandeConnexion {
  state: string;
  verifier: string;
  challenge: string;
}

export function nouvelleDemande(): DemandeConnexion {
  const verifier = b64url(randomBytes(48));
  return {
    state: b64url(randomBytes(32)),
    verifier,
    challenge: b64url(createHash("sha256").update(verifier).digest()),
  };
}

export function urlAutorisation(p: {
  clientId: string;
  redirectUri: string;
  state: string;
  challenge: string;
  email?: string;
}): string {
  const q = new URLSearchParams({
    client_id: p.clientId,
    redirect_uri: p.redirectUri,
    response_type: "code",
    scope: `${PORTEE_LECTURE_SEULE} ${PORTEE_IDENTITE}`,
    access_type: "offline", // jeton de rafraîchissement pour le job hebdomadaire
    prompt: "consent",
    include_granted_scopes: "false",
    state: p.state,
    code_challenge: p.challenge,
    code_challenge_method: "S256",
  });
  if (p.email) q.set("login_hint", p.email);
  return `${URL_AUTORISATION}?${q.toString()}`;
}

/** Contenu du cookie temporaire (httpOnly) qui accompagne la demande. */
export interface CookieDemande {
  state: string;
  verifier: string;
  tenantId: string;
  siteId: string;
  expire: number;
}

export function verifierRetour(
  cookie: CookieDemande | null,
  stateRecu: string | null,
  maintenant = Date.now(),
): CookieDemande | { erreur: string } {
  if (!cookie || !stateRecu) return { erreur: "Demande de connexion introuvable ou expirée." };
  if (cookie.expire < maintenant) return { erreur: "Demande de connexion expirée." };
  const a = Buffer.from(cookie.state);
  const b = Buffer.from(stateRecu);
  if (a.length !== b.length || !timingSafeEqual(a, b)) {
    return { erreur: "Paramètre de sécurité invalide." };
  }
  return cookie;
}

/** La portée accordée doit être la lecture seule, avec au plus l'identité OpenID (rien de plus). */
export function porteeAcceptable(scopeAccorde: string | undefined): boolean {
  const portees = (scopeAccorde ?? "").split(/\s+/).filter(Boolean);
  return (
    portees.includes(PORTEE_LECTURE_SEULE) &&
    portees.every((p) => p === PORTEE_LECTURE_SEULE || p === PORTEE_IDENTITE)
  );
}

/**
 * Identifiant du compte Google (`sub`) lu dans le jeton d'identité. Le jeton vient
 * directement du point de terminaison de Google, en TLS, côté serveur : OpenID Connect
 * permet alors de se passer de la vérification de signature.
 */
export function compteGoogle(idToken: string | undefined): string | null {
  const charge = idToken?.split(".")[1];
  if (!charge) return null;
  try {
    const sub = (JSON.parse(Buffer.from(charge, "base64url").toString("utf8")) as { sub?: unknown }).sub;
    return typeof sub === "string" && /^[0-9A-Za-z_-]{1,255}$/.test(sub) ? sub : null;
  } catch {
    return null;
  }
}

/**
 * Révoquer un jeton chez Google révoque toute l'autorisation du compte Google pour
 * l'application, donc les jetons de toutes ses connexions. On ne révoque que si aucune
 * autre connexion active (tous clients confondus) n'en dépend ; sinon seul notre secret
 * est détruit. Compte inconnu (connexion antérieure à l'identification) : révocation
 * seulement s'il n'existe aucune autre connexion active.
 */
export function revocationGooglePossible(
  compte: string | null,
  autresActives: readonly { compte_google: string | null }[],
): boolean {
  if (compte === null) return autresActives.length === 0;
  return !autresActives.some((a) => a.compte_google === null || a.compte_google === compte);
}

/**
 * Propriété Search Console correspondant au site : la propriété « domaine » est préférée,
 * puis la propriété « préfixe d'URL » du même hôte. Seules les propriétés où l'utilisateur
 * a un accès réel (pas « siteUnverifiedUser ») sont retenues.
 */
export function choisirPropriete(
  proprietes: { siteUrl: string; permissionLevel: string }[],
  urlRacine: string,
): string | null {
  const hote = new URL(urlRacine).hostname.toLowerCase().replace(/^www\./, "");
  const valides = proprietes.filter((p) => p.permissionLevel !== "siteUnverifiedUser");
  const domaine = valides.find((p) => p.siteUrl.toLowerCase() === `sc-domain:${hote}`);
  if (domaine) return domaine.siteUrl;
  const prefixe = valides.find((p) => {
    try {
      const u = new URL(p.siteUrl);
      return u.protocol === "https:" && u.hostname.toLowerCase().replace(/^www\./, "") === hote;
    } catch {
      return false;
    }
  });
  return prefixe?.siteUrl ?? null;
}
