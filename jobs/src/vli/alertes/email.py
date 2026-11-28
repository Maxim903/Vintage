"""E-mail récapitulatif des nouvelles alertes (F3), via l'interface ``EmailProvider``.

Idempotence : la clé d'envoi dépend du tenant, de l'ensemble des alertes et du destinataire ;
une clé déjà présente dans ``ops.email_envoye`` n'est jamais renvoyée. Le contenu est factuel : il
signale un changement de texte sans en interpréter la portée, et porte la mention
« Cet outil ne fournit aucun conseil juridique. »
"""

from __future__ import annotations

import hashlib
import html
from collections.abc import Sequence

from vli.ops import utcnow
from vli.providers.base import EmailMessage, EmailProvider
from vli.warehouse import Row, TenantScope, Warehouse

MENTION = "Cet outil ne fournit aucun conseil juridique."
MAX_LIGNES = 25
LIBELLES = {"MODIFICATION": "modifié", "ABROGATION": "abrogé", "CREATION": "créé"}


def cle_envoi(tenant_id: str, alertes: Sequence[Row]) -> str:
    ids = ",".join(sorted(a["alerte_id"] for a in alertes))
    return hashlib.sha256(f"{tenant_id}|{ids}".encode()).hexdigest()[:40]


def composer(
    alertes: Sequence[Row], changements: dict[str, Row], url_app: str
) -> tuple[str, str, str]:
    """Renvoie (sujet, html, texte)."""
    n = len(alertes)
    sujet = f"{n} page{'s' if n > 1 else ''} à revoir après un changement du Code du travail"
    lignes_txt, lignes_html = [], []
    for a in sorted(alertes, key=lambda x: x["priorite"])[:MAX_LIGNES]:
        c = changements.get(a["changement_id"], {})
        quoi = f"Article {c.get('num', '?')} {LIBELLES.get(str(c.get('type')), 'changé')}"
        effet = f", effet le {a['date_effet']}" if a.get("date_effet") else ""
        clics = f" — {a['clics_90j']} clics / 90 j" if a.get("clics_90j") is not None else ""
        verif = " [à vérifier]" if a.get("a_verifier") else ""
        if a.get("valeurs_perimees"):
            verif += f" — mentionne encore : {', '.join(a['valeurs_perimees'])}"
        lignes_txt.append(f"- {a['page_url']} : {quoi}{effet}{clics}{verif}")
        lignes_html.append(
            f'<li><a href="{html.escape(a["page_url"])}">{html.escape(a["page_url"])}</a> : '
            f"{html.escape(quoi + effet + clics + verif)}</li>"
        )
    reste = n - len(lignes_txt)
    suite = f"\n… et {reste} autre(s)." if reste > 0 else ""
    lien = f"{url_app.rstrip('/')}/alertes"
    texte = (
        "Des articles du Code du travail cités ou traités par vos pages ont changé.\n\n"
        + "\n".join(lignes_txt)
        + suite
        + f"\n\nDétail et suivi : {lien}\n\n{MENTION}\n"
    )
    corps = (
        "<p>Des articles du Code du travail cités ou traités par vos pages ont changé.</p>"
        f"<ul>{''.join(lignes_html)}</ul>"
        + (f"<p>… et {reste} autre(s).</p>" if reste > 0 else "")
        + f'<p><a href="{html.escape(lien)}">Voir le détail et suivre les alertes</a></p>'
        + f"<p><small>{MENTION}</small></p>"
    )
    return sujet, corps, texte


def envoyer_recapitulatif(
    wh: Warehouse,
    email: EmailProvider,
    tenant_id: str,
    destinataires: Sequence[str],
    changements: dict[str, Row],
    url_app: str,
    *,
    dry_run: bool = False,
) -> int:
    """Envoie les alertes non encore notifiées ; renvoie le nombre d'e-mails envoyés."""
    scope = TenantScope(wh, tenant_id)
    a_notifier = [a for a in scope.select("client.client_alerte") if not a.get("email_envoye_le")]
    if not a_notifier or not destinataires:
        return 0
    cle = cle_envoi(tenant_id, a_notifier)
    sujet, corps, texte = composer(a_notifier, changements, url_app)
    if dry_run:
        return 0
    envoyes = 0
    for dest in destinataires:
        # Suivi par destinataire : une reprise après un échec partiel ne renvoie jamais un
        # e-mail déjà accepté. La même clé est transmise au fournisseur (déduplication de son
        # côté si la réponse s'est perdue). Aucune adresse n'est stockée : seulement un hash.
        cle_dest = hashlib.sha256(f"{cle}|{dest}".encode()).hexdigest()[:40]
        if wh.select("ops.email_envoye", {"cle": cle_dest}):
            continue
        message_id = email.send(
            EmailMessage(
                destinataire=dest,
                sujet=sujet,
                html=corps,
                texte=texte,
                cle_idempotence=cle_dest,
                tags=("alerte-impact",),
            )
        )
        wh.insert_rows(
            "ops.email_envoye",
            [
                {
                    "cle": cle_dest,
                    "tenant_id": tenant_id,
                    "fournisseur": email.name,
                    "message_id": message_id,
                    "nb_alertes": len(a_notifier),
                    "nb_destinataires": 1,
                    "envoye_le": utcnow().isoformat(),
                }
            ],
        )
        envoyes += 1
    maintenant = utcnow().isoformat()
    scope.upsert(
        "client.client_alerte",
        [{**a, "email_envoye_le": maintenant} for a in a_notifier],
        key=("tenant_id", "alerte_id"),
    )
    return envoyes
