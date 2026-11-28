# Vintage Legal Intelligence

Plateforme SaaS de veille d'impact réglementaire pour les éditeurs de contenu juridique : quand un article du Code du travail change, les pages concernées du site client sont signalées sous 48 h, classées par trafic.

Document de référence : [`docs/dossier_v3.pdf`](docs/dossier_v3.pdf). Décisions : [`docs/decisions.md`](docs/decisions.md). Exploitation : [`docs/exploitation.md`](docs/exploitation.md). Qualité : [`docs/qualite/README.md`](docs/qualite/README.md).

> Cet outil ne fournit aucun conseil juridique.

## Organisation du dépôt

| Répertoire | Contenu |
|---|---|
| `apps/web` | Application Next.js (App Router, TypeScript, Tailwind) ; seule couche d'accès à BigQuery |
| `jobs` | Jobs Python (Cloud Run Jobs) : corpus LEGI, crawl, rattachement, alertes |
| `warehouse/schemas` | Schémas BigQuery (source unique, lus par Terraform et les tests) |
| `supabase` | Migrations PostgreSQL (RLS) et tests des politiques |
| `infra/terraform` | Infrastructure GCP pour `dev`, `preprod` et `prod` |

## Développement local

Jobs Python :

```bash
cd jobs && uv sync && uv run pytest
```

Tests RLS (base PostgreSQL 16 vide, encodage UTF8) :

```bash
cd jobs && VLI_TEST_DATABASE_URL=postgresql://postgres@localhost:5432/vli_test uv run pytest ../supabase/tests
```

Application web :

```bash
cd apps/web && npm ci && npm test && npm run dev
```

Terraform (aucun `apply` sans validation explicite) :

```bash
terraform -chdir=infra/terraform/envs/dev init -backend-config="bucket=<bucket-etat>"
```

## Licence

Copyright (c) 2026 Maxime DJONDO. Tous droits réservés.
