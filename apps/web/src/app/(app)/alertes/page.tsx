import { MentionJuridique } from "@/components/MentionJuridique";

export default function Alertes() {
  return (
    <section className="space-y-4">
      <h1 className="text-2xl font-semibold">Alertes d&apos;impact</h1>
      <MentionJuridique />
      <p className="text-slate-600">Aucune alerte pour le moment.</p>
    </section>
  );
}
