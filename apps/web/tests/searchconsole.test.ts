import { describe, expect, it } from "vitest";
import { createHash } from "node:crypto";
import { lireSigne, signer } from "../src/lib/cookie-signe";
import {
  choisirPropriete,
  nouvelleDemande,
  PORTEE_LECTURE_SEULE,
  porteeAcceptable,
  urlAutorisation,
  verifierRetour,
  type CookieDemande,
} from "../src/lib/searchconsole";

const SECRET = "x".repeat(40);

describe("connexion Search Console", () => {
  it("demande en lecture seule, hors ligne, avec PKCE S256", () => {
    const d = nouvelleDemande();
    expect(d.challenge).toBe(createHash("sha256").update(d.verifier).digest("base64url"));
    const u = new URL(
      urlAutorisation({ clientId: "c.apps.googleusercontent.com", redirectUri: "https://app/r", state: d.state, challenge: d.challenge }),
    );
    expect(u.searchParams.get("scope")).toBe(PORTEE_LECTURE_SEULE);
    expect(u.searchParams.get("access_type")).toBe("offline");
    expect(u.searchParams.get("code_challenge_method")).toBe("S256");
    expect(u.searchParams.get("state")).toBe(d.state);
    expect(nouvelleDemande().state).not.toBe(d.state);
  });

  it("le retour doit porter le même state, avant expiration", () => {
    const c: CookieDemande = { state: "abc", verifier: "v", tenantId: "t", siteId: "s", expire: 2000 };
    expect(verifierRetour(c, "abc", 1000)).toBe(c);
    expect(verifierRetour(c, "abd", 1000)).toHaveProperty("erreur");
    expect(verifierRetour(c, "abc", 3000)).toHaveProperty("erreur");
    expect(verifierRetour(null, "abc", 1000)).toHaveProperty("erreur");
    expect(verifierRetour(c, null, 1000)).toHaveProperty("erreur");
  });

  it("refuse toute portée plus large que la lecture seule", () => {
    expect(porteeAcceptable(PORTEE_LECTURE_SEULE)).toBe(true);
    expect(porteeAcceptable(`${PORTEE_LECTURE_SEULE} https://www.googleapis.com/auth/webmasters`)).toBe(false);
    expect(porteeAcceptable(undefined)).toBe(false);
  });

  it("cookie signé : falsification détectée", () => {
    const v = signer({ tenantId: "A" }, SECRET);
    expect(lireSigne<{ tenantId: string }>(v, SECRET)?.tenantId).toBe("A");
    const [, sig] = v.split(".");
    const falsifie = `${Buffer.from(JSON.stringify({ tenantId: "B" })).toString("base64url")}.${sig}`;
    expect(lireSigne(falsifie, SECRET)).toBeNull();
    expect(lireSigne(v, "y".repeat(40))).toBeNull();
    expect(lireSigne("n'importe quoi", SECRET)).toBeNull();
  });

  it("choisit la propriété du site, domaine d'abord, jamais une propriété non vérifiée", () => {
    const props = [
      { siteUrl: "https://www.editeur.fr/", permissionLevel: "siteOwner" },
      { siteUrl: "sc-domain:editeur.fr", permissionLevel: "siteFullUser" },
      { siteUrl: "sc-domain:autre.fr", permissionLevel: "siteOwner" },
    ];
    expect(choisirPropriete(props, "https://www.editeur.fr")).toBe("sc-domain:editeur.fr");
    expect(choisirPropriete(props.slice(0, 1), "https://editeur.fr")).toBe("https://www.editeur.fr/");
    expect(choisirPropriete([{ siteUrl: "sc-domain:editeur.fr", permissionLevel: "siteUnverifiedUser" }], "https://editeur.fr")).toBeNull();
    expect(choisirPropriete(props, "https://inconnu.fr")).toBeNull();
  });
});
