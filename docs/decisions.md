# Registre des décisions

Chaque décision porte un statut : **Validée** (tranchée par le porteur du projet) ou **Provisoire** (valeur par défaut retenue pour avancer, à confirmer).

| # | Sujet | Décision | Statut | Date |
|---|---|---|---|---|
| T1 | Fournisseur LLM | Vertex AI en région UE, derrière l'interface `LlmProvider` (changement de fournisseur possible sans toucher au métier) | Validée | 2026-11-28 |
| T2 | Source du corpus | Base LEGI de la DILA (archive complète puis incréments quotidiens, Licence Ouverte) ; API Légifrance (PISTE) éventuellement en contrôle ponctuel | Validée | 2026-11-28 |
| P1 | Périmètre du corpus | Code du travail, toute la Première partie « Les relations individuelles de travail » (L1xxx, R1xxx, D1xxx). Le dossier dit « Livre I », mais chacune des huit parties du code a son propre Livre Ier : la Première partie couvre le contrat de travail, la période d'essai, le licenciement et les prud'hommes | Validée | 2026-11-28 |
| T3 | Rattachement page → article | Citations explicites (L./R./D.) complétées par un LLM | Validée (cahier des charges) | 2026-11-28 |
| T6 | Orchestration | Cloud Run Jobs + Cloud Scheduler | Validée (cahier des charges) | 2026-11-28 |
| T8 | Graphe | Calculé dans BigQuery, pas de Neo4j | Validée (cahier des charges) | 2026-11-28 |
| N1 | E-mail transactionnel | Brevo, derrière l'interface `EmailProvider` | Validée | 2026-11-28 |
| Q1 | Seuil de confiance du rattachement | 0,7 : en dessous, l'alerte est marquée « à vérifier » | Provisoire | 2026-11-28 |
| Q2 | Seuils qualité IA (§15.1) | Extraction ≥ 90 % de précision ; alertes ≥ 85 % ; classification ≥ 85 % | Provisoire | 2026-11-28 |
| Q3 | Plan Stripe de test | Un plan « Veille » à 450 € HT / mois / site, en mode test | Provisoire | 2026-11-28 |
| Q4 | Quotas par défaut | 1 site, 2 000 pages suivies, budget LLM mensuel plafonné par tenant | Provisoire | 2026-11-28 |
| Q5 | Région Supabase | Paris (eu-west-3) | Provisoire | 2026-11-28 |
| Q6 | Site de démonstration | Site de test construit pour la tranche verticale, puis un site réel du segment 1 | Provisoire | 2026-11-28 |
| Q8 | Suppression des données à la résiliation | Purge complète 30 jours après la résiliation (délai de grâce pour un réabonnement) : BigQuery client, pages archivées, jetons Search Console, puis Supabase. Factures Stripe conservées (obligations comptables) | Provisoire | 2026-11-28 |
| Q9 | Portées OAuth Search Console | `webmasters.readonly` (lecture seule) plus `openid` (identifiant opaque du compte Google, sans e-mail ni profil, stocké dans `compte_google`). Révoquer un jeton chez Google révoque toute l'autorisation du compte : la révocation n'a lieu que si aucune autre connexion active n'utilise ce compte, sinon seul notre secret est détruit. Toute autre portée est refusée | Provisoire | 2026-12-07 |
| Q7 | Durées de conservation | Pages crawlées : durée de l'abonnement ; Search Console : 16 mois ; journaux : 13 mois | Provisoire | 2026-11-28 |

## Points ouverts
- Identifiants des projets GCP (dev, preprod, prod), compte de facturation, domaine de l'application et domaine d'envoi des e-mails.
- T7 : qui relit les alertes, à quel volume.
- Conditions de réutilisation de la base LEGI à vérifier avant la production (§10.1).
