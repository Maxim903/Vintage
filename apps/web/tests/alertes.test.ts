import { describe, expect, it } from "vitest";
import { aplatir, dateFr, estFuture, filtrer, fusionner, lots, type AlerteBrute, type Statut } from "../src/lib/alertes";
import { preparerRequeteMarts } from "../src/lib/server/requete-marts";

const base: AlerteBrute = {
  alerte_id: "a",
  site_id: "s",
  changement_id: "c1",
  article_id: "ART",
  page_url: "https://a.fr/1",
  clics_90j: 10,
  priorite: 2,
  statut: "A_TRAITER",
  a_verifier: false,
  score_rattachement: 1,
  date_effet: "2027-01-01",
  cree_le: "2026-11-28T00:00:00Z",
};

describe("fusionner", () => {
  it("le statut Supabase prime sur la copie BigQuery", () => {
    const [a] = fusionner([base], new Map<string, Statut>([["a", "TRAITEE"]]), new Map());
    expect(a.statut).toBe("TRAITEE");
  });
  it("trie par trafic décroissant, les pages sans trafic en dernier", () => {
    const vues = fusionner(
      [
        { ...base, alerte_id: "x", clics_90j: null, priorite: 1, page_url: "https://a.fr/x" },
        { ...base, alerte_id: "y", clics_90j: 900, priorite: 3, page_url: "https://a.fr/y" },
        { ...base, alerte_id: "z", clics_90j: 40, priorite: 2, page_url: "https://a.fr/z" },
      ],
      new Map(),
      new Map(),
    );
    expect(vues.map((v) => v.alerte_id)).toEqual(["y", "z", "x"]);
  });
  it("statut inconnu ramené à « À traiter » ; filtre par statut", () => {
    const vues = fusionner([{ ...base, statut: "BIZARRE" }], new Map(), new Map());
    expect(filtrer(vues, "A_TRAITER")).toHaveLength(1);
    expect(filtrer(vues, "TRAITEE")).toHaveLength(0);
    expect(filtrer(vues, "TOUTES")).toHaveLength(1);
  });
});

describe("utilitaires", () => {
  it("aplatit les dates BigQuery", () => {
    expect(aplatir<{ d: string }>({ d: { value: "2027-01-01" } }).d).toBe("2027-01-01");
  });
  it("formate les dates en français et repère les dates futures", () => {
    expect(dateFr("2027-01-01")).toBe("01/01/2027");
    expect(dateFr(null)).toBe("—");
    expect(estFuture("2027-01-01", new Date("2026-11-28"))).toBe(true);
    expect(estFuture("2026-01-01", new Date("2026-11-28"))).toBe(false);
  });
});

describe("preparerRequeteMarts", () => {
  it("liste blanche et paramètres", () => {
    const r = preparerRequeteMarts("vli-dev", "changement_article", "changement_id", ["a", "a", "b"]);
    expect(r.query).toContain("WHERE changement_id IN UNNEST(@ids)");
    expect(r.params.ids).toEqual(["a", "b"]);
    // @ts-expect-error colonne hors liste blanche
    expect(() => preparerRequeteMarts("vli-dev", "changement_article", "x; DROP", [])).toThrow();
  });
});

describe("lots", () => {
  it("couvre tous les éléments, dans l'ordre, sans dépasser la taille", () => {
    const ids = Array.from({ length: 2000 }, (_, i) => `id${i}`);
    const l = lots(ids, 200);
    expect(l).toHaveLength(10);
    expect(l.every((x) => x.length <= 200)).toBe(true);
    expect(l.flat()).toEqual(ids);
    expect(lots([], 200)).toEqual([]);
  });
});
