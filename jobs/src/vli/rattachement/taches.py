"""Tâches LLM du rattachement : prompts versionnés et schémas de sortie.

Toute modification d'un prompt ou d'un schéma impose d'incrémenter ``version_prompt``
(non-régression, §15.2) : le cache et la traçabilité reposent sur cette version.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from vli.llm import LlmJsonTask

# --- Extraction des notions d'un article ---------------------------------------------


class NotionExtraite(BaseModel):
    libelle: str = Field(min_length=3, max_length=120)
    situation_de_vie: str | None = Field(default=None, max_length=160)


class SortieNotions(BaseModel):
    notions: list[NotionExtraite] = Field(max_length=8)
    confiance: float = Field(ge=0, le=1)


TACHE_NOTIONS = LlmJsonTask(
    prompt_id="notions_article",
    version_prompt="v1",
    systeme=(
        "Tu analyses un article du Code du travail français pour un outil de veille. "
        "Tu identifies les notions juridiques qu'il traite (ex. « période d'essai », "
        "« indemnité de licenciement ») et, pour chacune, une situation de vie concrète où "
        "une personne la rencontre (ex. « être embauché en CDI »). Tu ne donnes aucun conseil "
        "juridique et tu n'interprètes pas la portée du texte. Libellés courts, au singulier, "
        "en minuscules, sans numéro d'article. Réponds uniquement en JSON : "
        '{"notions": [{"libelle": str, "situation_de_vie": str|null}], "confiance": nombre 0-1}.'
    ),
    gabarit="Article $num du Code du travail.\nTexte :\n$texte",
    schema=SortieNotions,
)


# --- Rattachement d'une page à des notions --------------------------------------------


class Rattachement(BaseModel):
    notion_id: str = Field(min_length=1, max_length=64)
    confiance: float = Field(ge=0, le=1)
    justification: str = Field(max_length=300)


class SortieRattachement(BaseModel):
    rattachements: list[Rattachement] = Field(max_length=15)
    confiance: float = Field(ge=0, le=1)


TACHE_RATTACHEMENT = LlmJsonTask(
    prompt_id="rattachement_page",
    version_prompt="v1",
    systeme=(
        "Tu relies une page web d'un éditeur juridique aux notions du Code du travail qu'elle "
        "traite réellement (pas une simple mention). Tu choisis uniquement parmi les notions "
        "candidates fournies, par leur identifiant. Une page peut n'en traiter aucune. Pour "
        "chaque notion retenue : un score de confiance entre 0 et 1 et une justification "
        "courte et factuelle. Réponds uniquement en JSON : "
        '{"rattachements": [{"notion_id": str, "confiance": nombre, "justification": str}], '
        '"confiance": nombre 0-1}.'
    ),
    gabarit=(
        "Notions candidates (identifiant : libellé) :\n$candidats\n\n"
        "Page : $url\nTitre : $titre\nTexte (extrait) :\n$texte"
    ),
    schema=SortieRattachement,
)

TEXTE_PAGE_MAX_CARACTERES = 8000
