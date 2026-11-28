import { LIBELLES_STATUT, type Statut } from "@/lib/alertes";

const COULEURS: Record<Statut, string> = {
  A_TRAITER: "bg-red-50 text-red-800 ring-red-200",
  TRAITEE: "bg-green-50 text-green-800 ring-green-200",
  NON_PERTINENTE: "bg-slate-100 text-slate-700 ring-slate-200",
};

export function BadgeStatut({ statut }: { statut: Statut }) {
  return (
    <span className={`inline-block rounded px-2 py-0.5 text-xs font-medium ring-1 ${COULEURS[statut]}`}>
      {LIBELLES_STATUT[statut]}
    </span>
  );
}

export function BadgeAVerifier() {
  return (
    <span
      title="Rattachement de la page à l'article sous le seuil de confiance : à confirmer."
      className="inline-block rounded bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-900 ring-1 ring-amber-300"
    >
      À vérifier
    </span>
  );
}
