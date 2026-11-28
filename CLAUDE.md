# Vintage Legal Intelligence — mémo projet

Document de référence : `docs/dossier_v3.pdf` (dossier stratégique et d'architecture v3.0). En cas de doute, le dossier fait foi ; les numéros de section (§) ci-dessous renvoient à ce dossier.

## 1. Le projet en bref

Plateforme SaaS qui aide les éditeurs de contenu juridique à savoir quelles pages mettre à jour, lesquelles créer, et où ils perdent leur visibilité face à l'IA. Chaque page du client est reliée au texte de loi qui la fonde (version d'article datée) et à la demande réelle des internautes.

Trois modules, par ordre de priorité (§3) :
- **P1 — Veille d'impact réglementaire** : « Quand un article change, vous savez dans les 48 heures quelles pages de votre site sont devenues inexactes, combien de trafic elles portent, et dans quel ordre les corriger. » **C'est le périmètre actuel.**
- P2 — Opportunités « pour agir » (score d'opportunité v2, §7) : plus tard.
- P3 — Visibilité dans les réponses IA (GEO) : plus tard, prototype seulement.

Cible prioritaire : éditeurs et legaltechs ayant plus de 300 pages juridiques (§4).

### Périmètre en cours : phases 0 à 2 de la feuille de route (§17)
- Phase 0 — Cadrage : choix du LLM, de la source du corpus, budget, ontologie.
- Phase 1 — Fondations et tranche verticale P1 : BigQuery, Supabase Auth + RLS, Stripe, CI/CD, corpus versionné quotidien, diff, crawl d'un site, première alerte. Passage : démonstration P1 de bout en bout sur un site client.
- Phase 2 — P1 en production : Search Console, priorisation par trafic, e-mails d'alerte, jeu de test annoté, précision des alertes mesurée. Passage : précision des alertes ≥ 85 % et premiers abonnés payants.

Corpus : **Code du travail (LEGITEXT000006072050), Première partie « Les relations individuelles de travail »** (articles L1xxx, R1xxx, D1xxx ; décision P1 dans `docs/decisions.md`), France, langue `fr`. Pas de Neo4j (§13) : le graphe se calcule dans BigQuery.

## 2. Vocabulaire

| Terme | Définition |
|---|---|
| Notion juridique | Concept de droit (ex. période d'essai) identifié dans un ou plusieurs articles. Nœud pivot du modèle. |
| Situation de vie | Contexte concret où une personne rencontre une notion (ex. perdre son emploi). |
| Requête « pour agir » | Requête qui appelle un modèle, un calcul, une démarche ou un professionnel ; résiste mieux aux réponses IA. |
| Requête « pour comprendre » | Requête à laquelle un paragraphe suffit ; très exposée aux AI Overviews. |
| LEGIARTI | Identifiant Légifrance stable d'un article (une version d'article = LEGIARTI + dates de vigueur). |
| LEGITEXT | Identifiant Légifrance d'un texte (ex. code). |
| Tenant | Client isolé dans la plateforme : ses données ne sont visibles que par lui. Toute donnée client porte un `tenant_id`. |
| Veille d'impact | Signalement des pages d'un site touchées par un changement de texte de loi. |
| AI Overview | Résumé IA en tête des résultats Google, actif en France depuis le 22 juillet 2026. |
| GEO | Optimisation pour être cité par les moteurs de réponse IA. |
| SERP | Page de résultats d'un moteur de recherche. |
| RLS | Row Level Security, règles d'accès ligne par ligne dans PostgreSQL. |
| Idempotence | Opération qui, rejouée, ne produit pas d'effet supplémentaire. |

## 3. Module P1 (§8)

Parcours : le client connecte son site (sitemap) et éventuellement sa Search Console → le système lit chaque page, détecte notions et articles cités, crée les liens page → notion → version d'article → à chaque rafraîchissement du corpus, détection des articles modifiés ou abrogés → alerte sur les pages liées (article, ancienne et nouvelle version, date d'effet, trafic, requêtes touchées) → le client marque l'alerte.

Exigences MVP :
- F1 Inventaire des pages et rattachement aux notions (score de confiance).
- F2 Détection des changements d'articles (différences entre versions LEGI).
- F3 Alerte par e-mail et dans l'interface, sous 48 h après publication au JO.
- F4 Classement des pages à revoir par trafic (Search Console) ou volume estimé.
- F5 Détection des pages citant un numéro d'article abrogé ou un montant périmé.

Statuts d'alerte : `A_TRAITER` (À traiter) | `TRAITEE` (Traitée) | `NON_PERTINENTE` (Non pertinente). Les statuts vivent dans Supabase et sont recopiés dans BigQuery.

Limites assumées : l'alerte dit qu'un article a changé et quelles pages en parlent ; elle **n'interprète jamais** la portée juridique. Sous le seuil de confiance, l'alerte est marquée « à vérifier ». La jurisprudence est hors périmètre.

## 4. Architecture et stack (§9)

| Composant | Technologie |
|---|---|
| Front-end | Next.js (App Router), React, Tailwind CSS, TypeScript |
| Auth + OLTP | Supabase (Auth, PostgreSQL, RLS sur toutes les tables de données utilisateur) |
| Facturation | Stripe : abonnement par site, Checkout, Customer Portal, webhooks signés et idempotents, état synchronisé dans Supabase |
| Entrepôt | BigQuery `europe-west9`, datasets `raw`, `staging`, `marts`, `client`, `ops` |
| Brut immuable | Google Cloud Storage, région UE |
| Jobs | Cloud Run Jobs + Cloud Scheduler, en Python |
| Secrets | Secret Manager ; jetons OAuth chiffrés |
| Infra | Terraform ; environnements `dev`, `preprod`, `prod` |
| CI | GitHub Actions |

Principes : BigQuery est la source de vérité des données analytiques (corpus, notions, pages, rattachements, trafic, alertes générées) ; payloads bruts immuables dans GCS ; chaque sortie d'IA rattachée à un modèle, une version de prompt et une date ; un appel payant n'est jamais payé deux fois ; moindre privilège ; données UE.

Propriété des données modifiables :

| Donnée | Propriétaire (écriture) | Copie |
|---|---|---|
| Comptes, tenants, membres, sites, quotas | Supabase | — |
| Abonnements (état Stripe) | Supabase, via le webhook Stripe | — |
| Statut d'une alerte (À traiter, Traitée, Non pertinente) | Supabase (action de l'utilisateur) | recopié dans `client.client_alerte` pour l'analyse, jamais relu par l'application |
| Corpus, changements, pages, rattachements, trafic, alertes générées | BigQuery (jobs) | — |

L'application lit le statut d'une alerte dans Supabase et les données de l'alerte dans BigQuery ; elle n'écrit jamais dans BigQuery.

Flux d'accès (§14.1) :
```
Navigateur --(session Supabase)--> Next.js (routes serveur)
Next.js (serveur) --> Supabase : profil, sites, alertes, quotas (RLS)
Next.js (serveur) --> BigQuery : agrégats (compte de service lecture seule, filtre tenant_id)
Google OAuth --> route serveur --> Secret Manager : jeton Search Console chiffré
Stripe --(webhook signé)--> route serveur --> Supabase : état de l'abonnement
```

Datasets BigQuery (§12) : `raw` (append-only), `staging` (reconstructible depuis raw), `marts` (schéma partagé, source de vérité), `client` (partitionné et filtré par `tenant_id`, jamais exposé à un autre client), `ops` (pipeline, coûts, qualité). Les 28 tables sont listées en annexe A ; tables clés pour P1 : `dim_article`, `dim_article_version`, `dim_notion`, `changement_article`, `client_page`, `client_page_notion`, `client_trafic_page`, `client_alerte`, `fait_cout_api`, `ref_modele_prompt`.

Pipeline (§11) : lot échoué repris sans doublon, erreurs dans `ops.pipeline_runs` ; JSON du LLM refusé s'il ne respecte pas le schéma ; traitement incrémental ; une alerte n'est émise qu'après écriture du changement et du rattachement dans BigQuery.

## 5. Règles impératives

### Git et GitHub
- Auteur et committer uniques : `Maxime DJONDO <maximedjondo6@gmail.com>` (configuré dans le dépôt). Vérifier avec `git log -1 --format=full`.
- **Jamais** de ligne `Co-Authored-By`, ni de mention de Claude, d'Anthropic ou d'un outil d'IA dans les commits, les PR, le code ou la documentation.
- Branche principale `main`. Une branche par jalon (`feat/fondations`, `feat/corpus`, `feat/alertes`…), fusionnée dans `main` par pull request.
- Commits en français, Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `chore:`, `infra:`), un commit par étape fonctionnelle.
- Pousser après chaque étape validée (`git push -u origin <branche>`). Jamais de `--force`, jamais de réécriture de l'historique de `main`.
- Aucun secret dans Git. Relire le diff avant chaque commit ; s'arrêter si une clé apparaît.

### Sécurité
- Isolation stricte par `tenant_id` : toute requête sur le dataset `client` est filtrée côté serveur ; tests automatisés prouvant qu'un client ne voit jamais les données d'un autre.
- La couche API serveur est le seul point d'accès à BigQuery ; quotas vérifiés côté serveur ; aucun identifiant envoyé au navigateur.
- OAuth Search Console : portée lecture seule, jetons chiffrés, révocables depuis l'interface.
- Comptes de service distincts : ingestion, application, crawl, synchronisation.

### IA
- Sortie LLM en JSON validé par schéma ; rejet automatique sinon (relance ou file de revue).
- Traçabilité : modèle, version du prompt, date, score de confiance.
- Sous le seuil de confiance : alerte « à vérifier ».
- Seuils de départ [À valider] : précision des alertes ≥ 85 %.

### Fournisseurs et coûts
- LLM, DataForSEO, Légifrance, e-mail : derrière une interface commune (adaptateurs interchangeables).
- Cache et idempotence sur tous les appels payants ; budgets plafonnés ; journal des coûts dans `ops` ; mode `--dry-run` qui estime le coût d'un lot.
- **Demander confirmation avant tout appel payant (LLM, DataForSEO) et avant tout `terraform apply`.**

### Crawl
- Uniquement les sites des clients, avec leur accord ; respect de `robots.txt` ; au plus 1 requête par seconde ; crawl hebdomadaire et incrémental.

### Juridique et RGPD (§1.4, §16)
- Mention « Cet outil ne fournit aucun conseil juridique. » visible sur les alertes et les exports.
- Tout est hébergé dans l'UE. Suppression complète des données d'un client à la résiliation. Aucune réutilisation croisée entre clients.
- Licence Ouverte (Etalab) : mentionner la source et la date de mise à jour du corpus.

### Qualité
- Tests : unitaires, politiques RLS, isolation entre clients, idempotence des webhooks Stripe et des jobs.
- Observabilité : `ops.pipeline_runs` ; alertes sur échec de lot et retard de détection au-delà de 48 h.
- Interface : chaque score affiche sa définition et sa date de calcul ; états vides, chargements et erreurs explicites ; WCAG 2.1 AA visée.

## 6. Méthode de travail
1. Plan par jalons avec critère de sortie ; accord avant de coder.
2. Trancher les points [À valider] avec le porteur du projet.
3. Tranche verticale d'abord (un site, un article modifié, une alerte affichée et envoyée), puis élargissement.
4. Fin de jalon : tests au vert, commit, push, pull request, résumé de ce qui marche et de ce qui reste.
