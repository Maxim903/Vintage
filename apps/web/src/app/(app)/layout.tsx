import Link from "next/link";
import { redirect } from "next/navigation";
import { tenantCourant, utilisateurConnecte } from "@/lib/server/tenant";

const NAV = [
  { href: "/cette-semaine", libelle: "Cette semaine" },
  { href: "/alertes", libelle: "Alertes d'impact" },
  { href: "/notions", libelle: "Notions" },
  { href: "/compte", libelle: "Compte" },
];

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const ctx = await tenantCourant();
  if (!ctx) {
    // Connecté mais sans organisation : première connexion -> écran « Bienvenue ».
    redirect((await utilisateurConnecte()) ? "/bienvenue" : "/connexion");
  }
  return (
    <div className="flex min-h-screen">
      <nav aria-label="Navigation principale" className="w-56 border-r border-slate-200 p-4">
        <p className="mb-6 font-semibold">Vintage Legal Intelligence</p>
        <ul className="space-y-2">
          {NAV.map((n) => (
            <li key={n.href}>
              <Link className="block rounded px-2 py-1 hover:bg-slate-100" href={n.href}>
                {n.libelle}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <main className="flex-1 p-8">{children}</main>
    </div>
  );
}
