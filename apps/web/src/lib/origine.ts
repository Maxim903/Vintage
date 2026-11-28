/**
 * Adresse publique de l'application, vue par le navigateur.
 *
 * Derrière Cloud Run, le serveur Next.js autonome écoute sur 0.0.0.0:8080 : `request.url`
 * vaut alors http://0.0.0.0:8080/…, inutilisable pour une redirection. On reconstruit
 * l'origine à partir des en-têtes transmis par le frontal (Host / X-Forwarded-*).
 */
const HOTE_VALIDE = /^[a-z0-9.-]+(:\d{1,5})?$/i;

export function originePublique(entetes: Headers, repli?: string): string {
  const hote = (entetes.get("x-forwarded-host") ?? entetes.get("host") ?? "").split(",")[0].trim();
  const proto = (entetes.get("x-forwarded-proto") ?? "https").split(",")[0].trim();
  if (hote && HOTE_VALIDE.test(hote) && !hote.startsWith("0.0.0.0")) {
    return `${proto === "http" && hote.startsWith("localhost") ? "http" : "https"}://${hote}`;
  }
  if (repli) return repli.replace(/\/$/, "");
  throw new Error("Origine publique introuvable");
}
