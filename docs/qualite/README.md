# Mesure de la qualité

## Jeu annoté (rattachement page → article)

Fichier CSV séparé par `;`, encodé en UTF-8, avec trois colonnes :

| Colonne | Contenu |
|---|---|
| `page_url` | adresse de la page |
| `texte` | texte de la page (ou extrait représentatif) |
| `articles_attendus` | numéros des articles que la page **traite réellement**, séparés par des virgules (ex. `L1221-19,L1221-20`) ; vide si aucun |

Le fichier `jeu_annote_modele.csv` montre le format. Le jeu de référence (100 à 200 pages, §15.2)
doit être relu par un juriste ou une personne formée ; les retours « Non pertinente » des
clients l'alimentent.

Commandes :

```bash
uv run vli qualite evaluer --jeu docs/qualite/jeu_annote_modele.csv
```

```bash
uv run vli qualite precision
```

`evaluer` mesure la précision et le rappel des citations explicites (aucun appel payant).
`precision` calcule la précision des alertes à partir des statuts posés par les clients
(« Traitée » = pertinente, « Non pertinente » = non pertinente) et l'enregistre dans
`ops.qualite_mesure`. Objectif de la phase 2 : précision ≥ 85 %.
