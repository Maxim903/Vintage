import { NextResponse, type NextRequest } from "next/server";
import { traiterEvenement, type EvenementStripe } from "@/lib/facturation";
import { exiger } from "@/lib/server/env";
import { stripe } from "@/lib/server/stripe";
import { depotFacturation } from "@/lib/server/supabase-service";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** Webhook Stripe : signature vérifiée sur le corps brut, traitement idempotent. */
export async function POST(request: NextRequest) {
  const signature = request.headers.get("stripe-signature");
  if (!signature) return NextResponse.json({ erreur: "signature absente" }, { status: 400 });
  const corps = await request.text();
  let evenement: EvenementStripe;
  try {
    evenement = stripe().webhooks.constructEvent(
      corps,
      signature,
      exiger("STRIPE_WEBHOOK_SECRET"),
    ) as unknown as EvenementStripe;
  } catch {
    return NextResponse.json({ erreur: "signature invalide" }, { status: 400 });
  }
  try {
    const r = await traiterEvenement(evenement, depotFacturation());
    return NextResponse.json(r);
  } catch {
    // 500 : Stripe relivrera l'événement (qui n'a pas été marqué traité).
    return NextResponse.json({ erreur: "traitement impossible" }, { status: 500 });
  }
}
