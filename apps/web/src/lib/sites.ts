/** Validation des sites déclarés par les clients (contrôle serveur, avant toute écriture). */

export type SiteValide = { urlRacine: string; sitemapUrl: string };

const IP_LITTERALE = /^(\d{1,3}\.){3}\d{1,3}$|^\[?[0-9a-f:]+\]?$/i;
const HOTES_INTERDITS = /(^|\.)(localhost|local|internal|intranet|lan|home|corp)$/i;

function hote(u: URL): string {
  return u.hostname.toLowerCase().replace(/\.$/, "").replace(/^www\./, "");
}

export function validerSite(urlRacine: string, sitemapUrl: string): SiteValide | { erreur: string } {
  let racine: URL;
  let sitemap: URL;
  try {
    racine = new URL(urlRacine.trim());
    sitemap = new URL(sitemapUrl.trim(), racine);
  } catch {
    return { erreur: "Adresse invalide." };
  }
  for (const u of [racine, sitemap]) {
    if (u.protocol !== "https:") return { erreur: "Le site doit être servi en https." };
    if (u.username || u.password) return { erreur: "Adresse avec identifiants refusée." };
    if (u.port && u.port !== "443") return { erreur: "Port non standard refusé." };
    if (IP_LITTERALE.test(u.hostname) || HOTES_INTERDITS.test(u.hostname) || !u.hostname.includes(".")) {
      return { erreur: "Indiquez le nom de domaine public du site." };
    }
  }
  if (hote(racine) !== hote(sitemap)) {
    return { erreur: "Le sitemap doit appartenir au même site." };
  }
  return { urlRacine: `https://${racine.hostname}`, sitemapUrl: sitemap.toString() };
}
