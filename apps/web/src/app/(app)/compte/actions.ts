"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { z } from "zod";
import type Stripe from "stripe";
import { abonnementsDuSiteAResilier, UUID } from "@/lib/facturation";
import { validerSite } from "@/lib/sites";
import { modeDemo } from "@/lib/server/demo";
import { envServeur, exiger } from "@/lib/server/env";
import { stripe } from "@/lib/server/stripe";
import { supabaseServeur } from "@/lib/server/supabase";
import { revocationGoogleSansImpact } from "@/lib/server/connexions-gsc";
import { supabaseService } from "@/lib/server/supabase-service";
import { tenantCourant } from "@/lib/server/tenant";

export type EtatFormulaire = { erreur?: string; ok?: string };

async function contexte() {
  const ctx = await tenantCourant();
  if (!ctx) redirect("/connexion");
  return ctx;
}

/** Ajout d'un site : validation serveur, quota vérifié côté serveur ET en base (déclencheur). */
export async function ajouterSite(_: EtatFormulaire, form: FormData): Promise<EtatFormulaire> {
  const ctx = await contexte();
  const v = validerSite(String(form.get("url_racine") ?? ""), String(form.get("sitemap_url") ?? ""));
  if ("erreur" in v) return { erreur: v.erreur };
  if (modeDemo()) return { ok: "Site ajouté (démonstration)." };
  const sb = await supabaseServeur();
  const [{ count }, { data: autorises }] = await Promise.all([
    sb.from("sites").select("id", { count: "exact", head: true }).eq("tenant_id", ctx.tenantId),
    sb.rpc("sites_autorises", { t: ctx.tenantId }),
  ]);
  if ((count ?? 0) >= Number(autorises ?? 0)) {
    return { erreur: "Quota de sites atteint : souscrivez un abonnement pour un site supplémentaire." };
  }
  const { error } = await sb
    .from("sites")
    .insert({ tenant_id: ctx.tenantId, url_racine: v.urlRacine, sitemap_url: v.sitemapUrl });
  if (error) {
    return { erreur: error.code === "23505" ? "Ce site est déjà suivi." : "Ajout impossible." };
  }
  revalidatePath("/compte");
  return { ok: "Site ajouté. Le premier crawl aura lieu une fois l'abonnement actif." };
}

export async function supprimerSite(form: FormData): Promise<void> {
  const ctx = await contexte();
  // Même règle que l'écran : la suppression (qui résilie l'abonnement) revient au propriétaire.
  if (ctx.role !== "proprietaire") throw new Error("Réservé au propriétaire du compte");
  const siteId = z.string().regex(UUID).parse(form.get("site_id"));
  if (modeDemo()) return;
  const sb = await supabaseServeur();
  // Le site doit appartenir au tenant (lecture soumise à la RLS).
  const { data: site } = await sb
    .from("sites")
    .select("id")
    .eq("id", siteId)
    .eq("tenant_id", ctx.tenantId)
    .maybeSingle();
  if (!site) return;
  // Résiliation des abonnements du site AVANT la suppression : en cas d'échec chez Stripe,
  // le site est conservé (jamais de facturation pour un site supprimé).
  await resilierAbonnementsDuSite(ctx.tenantId, site.id);
  // La RLS garantit que seul un site du tenant peut être supprimé.
  const { error } = await sb.from("sites").delete().eq("id", site.id).eq("tenant_id", ctx.tenantId);
  if (error) throw new Error("Suppression du site impossible");
  revalidatePath("/compte");
}

async function resilierAbonnementsDuSite(tenantId: string, siteId: string): Promise<void> {
  const service = supabaseService();
  const [{ data: client, error: e1 }, { data: enBase, error: e2 }] = await Promise.all([
    service.from("clients_stripe").select("stripe_customer_id").eq("tenant_id", tenantId).maybeSingle(),
    service.from("abonnements").select("stripe_subscription_id").eq("tenant_id", tenantId).eq("site_id", siteId),
  ]);
  // En cas de doute, le site est conservé : aucune suppression sur une lecture en échec.
  if (e1 || e2) throw new Error("Lecture de la facturation impossible");
  // Client pas encore lié (jamais abonné, ou Checkout dont le webhook n'est pas arrivé) :
  // rien à résilier ici ; un abonnement qui arriverait ensuite pour ce site supprimé est
  // résilié à la réception du webhook (voir traiterEvenement).
  if (!client?.stripe_customer_id) return;
  const chezStripe: Stripe.Subscription[] = [];
  for await (const a of stripe().subscriptions.list({ customer: client.stripe_customer_id, status: "all" })) {
    chezStripe.push(a);
  }
  const ids = abonnementsDuSiteAResilier(
    chezStripe,
    siteId,
    (enBase ?? []).map((a) => a.stripe_subscription_id as string),
  );
  for (const id of ids) {
    // L'état local est mis à jour par le webhook customer.subscription.deleted.
    await stripe().subscriptions.cancel(id, undefined, { idempotencyKey: `resiliation-site:${id}` });
  }
}

/** Abonnement d'un site : session Stripe Checkout créée côté serveur. */
export async function demarrerAbonnement(form: FormData): Promise<void> {
  const ctx = await contexte();
  const siteId = z.string().regex(UUID).parse(form.get("site_id"));
  if (modeDemo()) redirect("/compte?abonnement=demo");
  const sb = await supabaseServeur();
  // Le site doit appartenir au tenant (lecture soumise à la RLS).
  const { data: site } = await sb
    .from("sites")
    .select("id, url_racine")
    .eq("id", siteId)
    .eq("tenant_id", ctx.tenantId)
    .single();
  if (!site) throw new Error("Site introuvable");

  const service = supabaseService();
  // Un site déjà abonné ne peut pas ouvrir un second paiement (onglet ancien, double clic
  // après la fenêtre d'idempotence…) : sinon double facturation.
  const { data: actifs } = await service
    .from("abonnements")
    .select("stripe_subscription_id")
    .eq("tenant_id", ctx.tenantId)
    .eq("site_id", site.id)
    .in("statut", ["active", "trialing", "past_due"]);
  if (actifs && actifs.length > 0) redirect("/compte?abonnement=deja");

  const { data: client } = await service
    .from("clients_stripe")
    .select("stripe_customer_id")
    .eq("tenant_id", ctx.tenantId)
    .maybeSingle();
  // Un abonnement en cours de création chez Stripe (pas encore notifié) : on vérifie aussi
  // directement chez Stripe avant d'ouvrir une nouvelle session.
  if (client?.stripe_customer_id) {
    const enCours = await stripe().subscriptions.list({
      customer: client.stripe_customer_id,
      status: "all",
      limit: 100,
    });
    const doublon = enCours.data.some(
      (a) =>
        a.metadata?.site_id === site.id &&
        ["active", "trialing", "past_due", "incomplete"].includes(a.status),
    );
    if (doublon) redirect("/compte?abonnement=deja");
  }

  const base = exiger("URL_APP");
  const session = await stripe().checkout.sessions.create(
    {
      mode: "subscription",
      line_items: [{ price: exiger("STRIPE_PRIX_VEILLE"), quantity: 1 }],
      customer: client?.stripe_customer_id ?? undefined,
      client_reference_id: ctx.tenantId,
      metadata: { tenant_id: ctx.tenantId },
      subscription_data: { metadata: { tenant_id: ctx.tenantId, site_id: site.id } },
      success_url: `${base}/compte?abonnement=ok`,
      cancel_url: `${base}/compte?abonnement=annule`,
      locale: "fr",
    },
    // Un double clic ne crée pas deux sessions.
    { idempotencyKey: `checkout:${ctx.tenantId}:${site.id}:${new Date().toISOString().slice(0, 16)}` },
  );
  if (!session.url) throw new Error("Session de paiement indisponible");
  redirect(session.url);
}

/** Portail client Stripe : factures, moyen de paiement, résiliation. */
export async function ouvrirPortail(): Promise<void> {
  const ctx = await contexte();
  if (ctx.role !== "proprietaire") throw new Error("Réservé au propriétaire du compte");
  if (modeDemo()) redirect("/compte?portail=demo");
  const { data: client } = await supabaseService()
    .from("clients_stripe")
    .select("stripe_customer_id")
    .eq("tenant_id", ctx.tenantId)
    .maybeSingle();
  if (!client) redirect("/compte?portail=aucun");
  const portail = await stripe().billingPortal.sessions.create({
    customer: client.stripe_customer_id,
    return_url: `${envServeur().URL_APP ?? ""}/compte`,
    locale: "fr",
  });
  redirect(portail.url);
}

/** Révocation Search Console : jeton révoqué chez Google, secret supprimé, connexion close. */
export async function revoquerSearchConsole(form: FormData): Promise<void> {
  const ctx = await contexte();
  if (ctx.role !== "proprietaire") throw new Error("Réservé au propriétaire du compte");
  const id = z.string().regex(UUID).parse(form.get("connexion_id"));
  if (modeDemo()) redirect("/compte?gsc=revoque");
  const { lireJeton, secretIntrouvable, supprimerJeton } = await import("@/lib/server/coffre-jetons");
  const { revoquerChezGoogle } = await import("@/lib/server/google-oauth");
  const service = supabaseService();
  const { data: c } = await service
    .from("connexions_search_console")
    .select("id, secret_ref, revoque_le, compte_google")
    .eq("id", id)
    .eq("tenant_id", ctx.tenantId) // jamais la connexion d'un autre client
    .maybeSingle();
  if (!c || c.revoque_le) redirect("/compte");
  // Le secret n'est détruit qu'une fois la révocation obtenue chez Google : détruit avant,
  // il ne permettrait plus jamais de révoquer un jeton resté valide. En cas d'échec, la
  // connexion reste intacte et l'utilisateur peut réessayer.
  // Révoquer chez Google couperait toutes les connexions du même compte Google (y compris
  // celles d'autres sites) : dans ce cas, seul notre secret est détruit.
  const chezGoogle = await revocationGoogleSansImpact(
    service,
    (c.compte_google as string | null) ?? null,
    c.id,
  );
  let revoque = true;
  if (chezGoogle) {
    try {
      await revoquerChezGoogle(await lireJeton(c.secret_ref, c.id));
    } catch (e) {
      // Secret déjà supprimé : plus aucun jeton à révoquer de notre côté.
      revoque = secretIntrouvable(e);
    }
  }
  if (!revoque) redirect("/compte?gsc=echec_revocation");
  await supprimerJeton(c.secret_ref).catch((e) => {
    if (!secretIntrouvable(e)) throw e;
  });
  const { error } = await service
    .from("connexions_search_console")
    .update({ revoque_le: new Date().toISOString(), secret_ref: "revoque" })
    .eq("id", c.id)
    .eq("tenant_id", ctx.tenantId);
  if (error) throw new Error("Enregistrement de la révocation impossible");
  revalidatePath("/compte");
  redirect(chezGoogle ? "/compte?gsc=revoque" : "/compte?gsc=revoque_partage");
}
