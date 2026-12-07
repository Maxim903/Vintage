import Stripe from "stripe";
import { describe, expect, it } from "vitest";
import {
  abonnementsDuSiteAResilier,
  mapperAbonnement,
  traiterEvenement,
  type AbonnementStripe,
  type DepotFacturation,
  type EvenementStripe,
  type ParamsAbonnement,
} from "../src/lib/facturation";
import { validerSite } from "../src/lib/sites";

const T = "11111111-1111-4111-8111-111111111111";
const S = "33333333-3333-4333-8333-333333333333";

function abo(status: string, extra: Partial<AbonnementStripe> = {}): AbonnementStripe {
  return {
    id: "sub_1",
    customer: "cus_1",
    status,
    cancel_at_period_end: false,
    metadata: { tenant_id: T, site_id: S },
    items: { data: [{ price: { id: "price_veille" }, quantity: 1, current_period_end: 1798761600 }] },
    ...extra,
  };
}

/** Dépôt en mémoire reproduisant les règles des fonctions SQL (idempotence, ordre). */
class DepotMemoire implements DepotFacturation {
  traites = new Set<string>();
  recus = new Set<string>();
  clients = new Map<string, string>();
  abonnements = new Map<string, ParamsAbonnement>();
  echouer = false;
  async recevoir(id: string) {
    this.recus.add(id);
    return !this.traites.has(id);
  }
  async marquerTraite(id: string) {
    this.traites.add(id);
  }
  async lierClient(t: string, c: string) {
    this.clients.set(t, c);
  }
  sitesSupprimes = new Set<string>();
  resilies: string[] = [];
  async siteExiste(site: string) {
    return !this.sitesSupprimes.has(site);
  }
  async resilierChezStripe(id: string) {
    this.resilies.push(id);
  }
  async appliquerAbonnement(p: ParamsAbonnement) {
    if (this.echouer) throw new Error("base indisponible");
    const avant = this.abonnements.get(p.subscription);
    if (avant && avant.evenementCree > p.evenementCree) return false;
    this.abonnements.set(p.subscription, p);
    return true;
  }
}

const evt = (id: string, type: string, created: number, object: unknown): EvenementStripe => ({
  id,
  type,
  created,
  data: { object },
});

describe("webhooks Stripe", () => {
  it("un événement rejoué n'est traité qu'une fois", async () => {
    const d = new DepotMemoire();
    const e = evt("evt_1", "customer.subscription.created", 100, abo("active"));
    expect((await traiterEvenement(e, d)).statut).toBe("traite");
    expect(await traiterEvenement(e, d)).toEqual({ statut: "deja_traite" });
  });

  it("un événement ancien livré en retard ne régresse pas l'état", async () => {
    const d = new DepotMemoire();
    await traiterEvenement(evt("evt_2", "customer.subscription.updated", 200, abo("active")), d);
    const r = await traiterEvenement(evt("evt_1", "customer.subscription.created", 100, abo("incomplete")), d);
    expect(r.statut).toBe("ignore");
    expect(d.abonnements.get("sub_1")?.statut).toBe("active");
  });

  it("un échec laisse l'événement non traité pour que Stripe le relivre", async () => {
    const d = new DepotMemoire();
    d.echouer = true;
    const e = evt("evt_3", "customer.subscription.deleted", 300, abo("canceled"));
    await expect(traiterEvenement(e, d)).rejects.toThrow();
    expect(d.traites.has("evt_3")).toBe(false);
    d.echouer = false;
    expect((await traiterEvenement(e, d)).statut).toBe("traite");
  });

  it("abonnement arrivé après la suppression de son site : résilié chez Stripe", async () => {
    const d = new DepotMemoire();
    d.sitesSupprimes.add(S);
    const r = await traiterEvenement(evt("evt_9", "customer.subscription.created", 100, abo("active")), d);
    expect(r.statut).toBe("traite");
    expect(d.resilies).toEqual(["sub_1"]);
    // La résiliation elle-même (statut canceled) n'en déclenche pas une autre.
    await traiterEvenement(evt("evt_10", "customer.subscription.deleted", 200, abo("canceled")), d);
    expect(d.resilies).toEqual(["sub_1"]);
  });

  it("abonnement d'un site existant : jamais résilié", async () => {
    const d = new DepotMemoire();
    await traiterEvenement(evt("evt_11", "customer.subscription.created", 100, abo("active")), d);
    expect(d.resilies).toEqual([]);
  });

  it("Checkout : lie le client Stripe au tenant des métadonnées serveur", async () => {
    const d = new DepotMemoire();
    await traiterEvenement(
      evt("evt_4", "checkout.session.completed", 1, {
        id: "cs_1",
        mode: "subscription",
        customer: "cus_9",
        metadata: { tenant_id: T },
      }),
      d,
    );
    expect(d.clients.get(T)).toBe("cus_9");
    const r = await traiterEvenement(
      evt("evt_5", "checkout.session.completed", 1, {
        id: "cs_2",
        mode: "subscription",
        customer: "cus_x",
        metadata: { tenant_id: "pas-un-uuid" },
      }),
      d,
    );
    expect(r.statut).toBe("ignore");
  });

  it("abonnement sans tenant valide : refusé (erreur, relivraison)", () => {
    expect(() => mapperAbonnement(abo("active", { metadata: {} }), 1)).toThrow();
  });

  it("fin de période lue sur les éléments de l'abonnement", () => {
    const p = mapperAbonnement(abo("active"), 1);
    expect(p.finPeriode).toBe("2027-01-01T00:00:00.000Z");
    expect(p).toMatchObject({ tenant: T, site: S, prix: "price_veille", quantite: 1 });
  });

  it("signature : seul un corps signé avec le secret du webhook est accepté", () => {
    const stripe = new Stripe("sk_test_factice");
    const secret = "whsec_test_factice";
    const corps = JSON.stringify({ id: "evt_s", type: "x", created: 1, data: { object: {} } });
    const entete = stripe.webhooks.generateTestHeaderString({ payload: corps, secret });
    expect(stripe.webhooks.constructEvent(corps, entete, secret).id).toBe("evt_s");
    expect(() => stripe.webhooks.constructEvent(corps.replace("evt_s", "evt_z"), entete, secret)).toThrow();
    expect(() => stripe.webhooks.constructEvent(corps, entete, "whsec_autre")).toThrow();
  });
});

describe("validerSite", () => {
  it("accepte un site public en https et normalise la racine", () => {
    expect(validerSite("https://www.editeur.fr/blog", "/sitemap.xml")).toEqual({
      urlRacine: "https://www.editeur.fr",
      sitemapUrl: "https://www.editeur.fr/sitemap.xml",
    });
  });
  it.each([
    ["http://editeur.fr", "/sitemap.xml"],
    ["https://127.0.0.1", "/sitemap.xml"],
    ["https://localhost", "/sitemap.xml"],
    ["https://admin.internal", "/sitemap.xml"],
    ["https://[::1]", "/sitemap.xml"],
    ["https://editeur.fr:8443", "/sitemap.xml"],
    ["https://user:pw@editeur.fr", "/sitemap.xml"],
    ["https://editeur.fr", "https://autre.fr/sitemap.xml"],
    ["pas une url", "x"],
  ])("refuse %s + %s", (racine, sitemap) => {
    expect(validerSite(racine, sitemap)).toHaveProperty("erreur");
  });
});

describe("suppression d'un site : abonnements à résilier", () => {
  const sub = (id: string, status: string, site?: string) => ({
    id,
    status,
    metadata: (site ? { tenant_id: T, site_id: site } : {}) as Record<string, string>,
  });
  it("résilie les abonnements en cours du site, et seulement ceux-là", () => {
    const autre = "44444444-4444-4444-8444-444444444444";
    expect(
      abonnementsDuSiteAResilier(
        [
          sub("sub_actif", "active", S),
          sub("sub_retard", "past_due", S),
          sub("sub_attente", "incomplete", S),
          sub("sub_fini", "canceled", S),
          sub("sub_expire", "incomplete_expired", S),
          sub("sub_autre", "active", autre),
        ],
        S,
        [],
      ),
    ).toEqual(["sub_actif", "sub_retard", "sub_attente"]);
  });
  it("retient aussi un abonnement rattaché au site en base mais sans métadonnée", () => {
    expect(abonnementsDuSiteAResilier([sub("sub_ancien", "active")], S, ["sub_ancien"])).toEqual([
      "sub_ancien",
    ]);
  });
});
