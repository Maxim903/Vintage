import { describe, expect, it } from "vitest";
import { articlesDeLaNotion, ID_NOTION, pagesDeLaNotion, type LienPage } from "../src/lib/notions";

const v = (version_id: string, article_id: string, etat: string, date_debut: string) => ({
  version_id, article_id, num: "L1", etat, date_debut, date_fin: null, texte: "t",
});

describe("fiche notion", () => {
  it("identifiant de notion strict", () => {
    expect(ID_NOTION.test("N0123456789abcde")).toBe(true);
    expect(ID_NOTION.test("N0123'; DROP")).toBe(false);
  });

  it("articles avec historique trié et version en vigueur", () => {
    const e = { notion_id: "N", article_version_id: "V1", score_confiance: 0.9, modele_llm: "m", version_prompt: "v1", extrait_le: "x", statut_validation: "AUTO" };
    const [a] = articlesDeLaNotion([e], [v("V1", "A", "VIGUEUR", "2008-01-01")], [
      v("V1", "A", "VIGUEUR", "2008-01-01"),
      v("V2", "A", "VIGUEUR_DIFF", "2027-01-01"),
      v("V0", "A", "MODIFIE", "2000-01-01"),
      v("X", "B", "VIGUEUR", "2010-01-01"),
    ]);
    expect(a.versions.map((x) => x.version_id)).toEqual(["V2", "V1", "V0"]);
    expect(a.enVigueur?.version_id).toBe("V1");
  });

  it("pages par notion ou par article, meilleur score, sans doublon", () => {
    const l = (page_url: string, article_id: string | null, notion_id: string | null, s: number): LienPage => ({
      page_url, article_id, notion_id, methode: "LLM", score_rattachement: s, detecte_le: "x",
    });
    const pages = pagesDeLaNotion(
      [l("p1", "A", null, 0.9), l("p1", null, "N", 0.95), l("p2", "Z", null, 1), l("p3", null, "N", 0.5)],
      "N",
      ["A"],
    );
    expect(pages.map((p) => [p.page_url, p.score_rattachement])).toEqual([["p1", 0.95], ["p3", 0.5]]);
  });
});
