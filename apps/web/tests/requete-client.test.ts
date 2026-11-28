import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ErreurIsolationTenant, preparerRequeteClient } from "../src/lib/server/requete-client";
import { TABLES_CLIENT } from "../src/lib/server/tables-client";

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";

describe("preparerRequeteClient", () => {
  it("ajoute toujours le filtre tenant_id en paramètre", () => {
    const r = preparerRequeteClient("vli-dev", A, {
      table: "client_alerte",
      colonnes: ["alerte_id", "page_url"],
    });
    expect(r.query).toContain("WHERE tenant_id = @tenant_id");
    expect(r.params.tenant_id).toBe(A);
    expect(r.query).not.toContain(A);
  });

  it("refuse un tenant absent ou invalide", () => {
    for (const t of ["", "x", "' OR 1=1 --"]) {
      expect(() =>
        preparerRequeteClient("vli-dev", t, { table: "client_alerte", colonnes: ["alerte_id"] }),
      ).toThrow(ErreurIsolationTenant);
    }
  });

  it("refuse un filtre sur un autre tenant", () => {
    expect(() =>
      preparerRequeteClient("vli-dev", A, {
        table: "client_alerte",
        colonnes: ["alerte_id"],
        egal: { tenant_id: B },
      }),
    ).toThrow(ErreurIsolationTenant);
    expect(() =>
      preparerRequeteClient("vli-dev", A, {
        table: "client_alerte",
        colonnes: ["alerte_id"],
        dans: { tenant_id: [A, B] },
      }),
    ).toThrow(ErreurIsolationTenant);
  });

  it("passe les valeurs en paramètres, jamais dans le SQL", () => {
    const r = preparerRequeteClient("vli-dev", A, {
      table: "client_alerte",
      colonnes: ["alerte_id"],
      egal: { statut: "A_TRAITER' OR '1'='1" },
      trierPar: [{ colonne: "clics_90j", sens: "DESC" }],
      limite: 10,
    });
    expect(r.query).not.toContain("OR '1'='1");
    expect(r.query).toMatch(/ORDER BY clics_90j DESC LIMIT 10$/);
  });

  it("refuse tables et colonnes hors liste blanche", () => {
    expect(() =>
      preparerRequeteClient("vli-dev", A, {
        table: "client_alerte",
        // @ts-expect-error colonne inconnue
        colonnes: ["1; DROP TABLE x"],
      }),
    ).toThrow();
    expect(() =>
      // @ts-expect-error table inconnue
      preparerRequeteClient("vli-dev", A, { table: "dim_article", colonnes: ["article_id"] }),
    ).toThrow();
  });

  it("plafonne la limite", () => {
    const r = preparerRequeteClient("vli-dev", A, {
      table: "client_page",
      colonnes: ["page_url"],
      limite: 1e9,
    });
    expect(r.query).toMatch(/LIMIT 5000$/);
  });
});

describe("liste blanche cohérente avec warehouse/schemas/client", () => {
  const dir = join(__dirname, "../../../warehouse/schemas/client");
  for (const f of readdirSync(dir)) {
    const table = f.replace(/\.json$/, "") as keyof typeof TABLES_CLIENT;
    it(table, () => {
      const champs = JSON.parse(readFileSync(join(dir, f), "utf8")).fields.map(
        (c: { name: string }) => c.name,
      );
      expect(TABLES_CLIENT[table]).toBeDefined();
      for (const c of TABLES_CLIENT[table]) expect(champs).toContain(c);
    });
  }
});
