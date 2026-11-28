/** Mention obligatoire (§1.4) sur les alertes et les exports. */
export const MENTION_AUCUN_CONSEIL = "Cet outil ne fournit aucun conseil juridique.";

export function MentionJuridique() {
  return (
    <p role="note" className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
      {MENTION_AUCUN_CONSEIL} Les alertes signalent qu&apos;un texte a changé ; elles n&apos;en
      interprètent pas la portée.
    </p>
  );
}
