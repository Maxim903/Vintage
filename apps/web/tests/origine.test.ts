import { describe, expect, it } from "vitest";
import { originePublique } from "../src/lib/origine";

const h = (e: Record<string, string>) => new Headers(e);

describe("originePublique", () => {
  it("utilise l'hôte public transmis par Cloud Run, jamais 0.0.0.0", () => {
    expect(originePublique(h({ host: "vli-app-1.europe-west9.run.app" }))).toBe(
      "https://vli-app-1.europe-west9.run.app",
    );
    expect(originePublique(h({ "x-forwarded-host": "app.exemple.fr", host: "0.0.0.0:8080" }))).toBe(
      "https://app.exemple.fr",
    );
  });
  it("se replie sur l'URL configurée si l'hôte est interne ou absent", () => {
    expect(originePublique(h({ host: "0.0.0.0:8080" }), "https://app.fr/")).toBe("https://app.fr");
    expect(() => originePublique(h({}))).toThrow();
  });
  it("refuse un en-tête Host malformé (injection)", () => {
    expect(originePublique(h({ host: "evil.fr/x?y" }), "https://app.fr")).toBe("https://app.fr");
  });
  it("http seulement pour localhost en développement", () => {
    expect(originePublique(h({ host: "localhost:3000", "x-forwarded-proto": "http" }))).toBe(
      "http://localhost:3000",
    );
    expect(originePublique(h({ host: "app.fr", "x-forwarded-proto": "http" }))).toBe("https://app.fr");
  });
});
