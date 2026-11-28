"use client";

import { useActionState } from "react";
import { ajouterSite, type EtatFormulaire } from "./actions";

export function FormulaireSite() {
  const [etat, action, enCours] = useActionState<EtatFormulaire, FormData>(ajouterSite, {});
  return (
    <form action={action} className="grid gap-2 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
      <label className="text-sm">
        Adresse du site
        <input
          name="url_racine"
          type="url"
          required
          placeholder="https://www.mon-site-juridique.fr"
          className="mt-1 w-full rounded border border-slate-300 px-3 py-2"
        />
      </label>
      <label className="text-sm">
        Sitemap
        <input
          name="sitemap_url"
          required
          defaultValue="/sitemap.xml"
          className="mt-1 w-full rounded border border-slate-300 px-3 py-2"
        />
      </label>
      <button
        type="submit"
        disabled={enCours}
        className="rounded bg-slate-900 px-4 py-2 text-white disabled:opacity-50"
      >
        Ajouter
      </button>
      <p aria-live="polite" className="text-sm sm:col-span-3">
        {etat.erreur && <span className="text-red-700">{etat.erreur}</span>}
        {etat.ok && <span className="text-green-800">{etat.ok}</span>}
      </p>
    </form>
  );
}
