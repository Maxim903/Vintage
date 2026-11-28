"use client";

import { createBrowserClient } from "@supabase/ssr";
import { useState } from "react";

/**
 * Connexion par lien magique. Seules l'URL Supabase et la clé publique « anon »
 * (conçue pour le navigateur, protégée par la RLS) sont exposées.
 */
export function FormulaireConnexion() {
  const [email, setEmail] = useState("");
  const [etat, setEtat] = useState<"repos" | "envoi" | "envoye" | "erreur">("repos");

  async function envoyer(e: React.FormEvent) {
    e.preventDefault();
    setEtat("envoi");
    const sb = createBrowserClient(
      process.env.NEXT_PUBLIC_SUPABASE_URL!,
      process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!,
    );
    const { error } = await sb.auth.signInWithOtp({
      email,
      options: { emailRedirectTo: `${window.location.origin}/auth/callback` },
    });
    setEtat(error ? "erreur" : "envoye");
  }

  return (
    <form onSubmit={envoyer} className="space-y-3">
      <label htmlFor="email" className="block text-sm font-medium">
        Adresse e-mail
      </label>
      <input
        id="email"
        type="email"
        required
        autoComplete="email"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        className="w-full rounded border border-slate-300 px-3 py-2"
      />
      <button
        type="submit"
        disabled={etat === "envoi"}
        className="w-full rounded bg-slate-900 px-3 py-2 text-white disabled:opacity-50"
      >
        Recevoir un lien de connexion
      </button>
      <p aria-live="polite" className="text-sm">
        {etat === "envoye" && "Lien envoyé : consultez votre boîte de réception."}
        {etat === "erreur" && "L'envoi a échoué. Réessayez dans quelques instants."}
      </p>
    </form>
  );
}
