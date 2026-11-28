import "server-only";
import Stripe from "stripe";
import { exiger } from "./env";

let client: Stripe | null = null;

/** Client Stripe côté serveur uniquement : la clé secrète ne quitte jamais le serveur. */
export function stripe(): Stripe {
  client ??= new Stripe(exiger("STRIPE_SECRET_KEY"));
  return client;
}
