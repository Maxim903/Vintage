"use client";

import { useActionState } from "react";
import { creerOrganisation, type EtatBienvenue } from "./actions";

export function FormulaireBienvenue() {
  const [etat, action, enCours] = useActionState<EtatBienvenue, FormData>(creerOrganisation, {});
  return (
    <form action={action} className="space-y-3">
      <label htmlFor="nom" className="block text-sm font-medium">
        Nom de votre organisation
      </label>
      <input
        id="nom"
        name="nom"
        required
        minLength={2}
        maxLength={200}
        placeholder="Ex. Éditions Juridiques Dupont"
        className="w-full rounded border border-slate-300 px-3 py-2"
      />
      <button
        type="submit"
        disabled={enCours}
        className="w-full rounded bg-slate-900 px-3 py-2 text-white disabled:opacity-50"
      >
        Créer mon espace
      </button>
      <p aria-live="polite" className="text-sm text-red-700">
        {etat.erreur}
      </p>
    </form>
  );
}
