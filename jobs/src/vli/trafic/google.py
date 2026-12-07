"""Client réel de l'API Search Console (lecture seule) et coffre des jetons chiffrés."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date

from vli.config import requise
from vli.trafic.search_console import TAILLE_PAGE, AccesPerdu, Connexion

URL_JETON = "https://oauth2.googleapis.com/token"
URL_API = "https://searchconsole.googleapis.com/webmasters/v3/sites"
# Erreurs OAuth propres au jeton d'un client (révoqué, expiré) : seules celles-ci sont
# traitées comme une perte d'accès normale ; toute autre erreur fait échouer le lot.
ERREURS_JETON_CLIENT = {"invalid_grant"}


def erreur_oauth(e: urllib.error.HTTPError) -> str:
    try:
        corps = json.loads(e.read() or b"{}")
    except (ValueError, OSError):
        return ""
    return str(corps.get("error", "")) if isinstance(corps, dict) else ""


def lire_jeton(reference: str, connexion_id: str, cle_kms: str) -> str:
    """Jeton de rafraîchissement : Secret Manager (chiffré) puis déchiffrement Cloud KMS."""
    from google.cloud import kms, secretmanager

    if "/secrets/gsc-" not in reference:
        raise AccesPerdu(f"Référence de secret invalide pour {connexion_id}")
    chiffre = (
        secretmanager.SecretManagerServiceClient()
        .access_secret_version(name=f"{reference}/versions/latest")
        .payload.data
    )
    clair = kms.KeyManagementServiceClient().decrypt(
        request={
            "name": cle_kms,
            "ciphertext": chiffre,
            "additional_authenticated_data": connexion_id.encode(),
        }
    )
    return str(clair.plaintext.decode())


def _post(
    url: str, corps: bytes, entetes: dict[str, str], timeout: float = 60
) -> dict[str, object]:
    req = urllib.request.Request(url, data=corps, headers=entetes, method="POST")  # noqa: S310
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (URL fixe https)
        data: dict[str, object] = json.loads(r.read())
    return data


@dataclass
class ClientGoogleSearchConsole:
    client_id: str
    client_secret: str
    cle_kms: str
    _jetons: dict[str, str] = field(default_factory=dict)

    @classmethod
    def depuis_env(cls) -> ClientGoogleSearchConsole:
        return cls(
            requise("GOOGLE_OAUTH_CLIENT_ID"),
            requise("GOOGLE_OAUTH_CLIENT_SECRET"),
            requise("KMS_CLE_JETONS"),
        )

    def _acces(self, c: Connexion) -> str:
        if c.id not in self._jetons:
            rafraichissement = lire_jeton(c.secret_ref, c.id, self.cle_kms)
            try:
                data = _post(
                    URL_JETON,
                    urllib.parse.urlencode(
                        {
                            "client_id": self.client_id,
                            "client_secret": self.client_secret,
                            "refresh_token": rafraichissement,
                            "grant_type": "refresh_token",
                        }
                    ).encode(),
                    {"content-type": "application/x-www-form-urlencoded"},
                )
            except urllib.error.HTTPError as e:
                if erreur_oauth(e) in ERREURS_JETON_CLIENT:
                    raise AccesPerdu(c.id) from None
                # invalid_client, unauthorized_client… : notre configuration est en cause,
                # le lot doit échouer (alerte d'exploitation) et non passer en silence.
                raise
            self._jetons[c.id] = str(data["access_token"])
        return self._jetons[c.id]

    def requete(
        self, connexion: Connexion, debut: date, fin: date, debut_ligne: int
    ) -> list[dict[str, object]]:
        url = f"{URL_API}/{urllib.parse.quote(connexion.propriete, safe='')}/searchAnalytics/query"
        corps = {
            "startDate": debut.isoformat(),
            "endDate": fin.isoformat(),
            "dimensions": ["page"],
            "rowLimit": TAILLE_PAGE,
            "startRow": debut_ligne,
            "dataState": "all",
        }
        try:
            data = _post(
                url,
                json.dumps(corps).encode(),
                {
                    "authorization": f"Bearer {self._acces(connexion)}",
                    "content-type": "application/json",
                },
            )
        except urllib.error.HTTPError as e:
            if e.code == 403:
                # Le compte Google n'a plus accès à la propriété (droits retirés par le client).
                raise AccesPerdu(connexion.id) from None
            raise
        lignes = data.get("rows", [])
        return lignes if isinstance(lignes, list) else []


def revoquer_connexion(
    connexion: dict[str, str | None], cle_kms: str, chez_google: bool = True
) -> None:
    """Révoque le jeton chez Google (si ``chez_google``) puis supprime le secret (idempotent)."""
    from google.api_core.exceptions import NotFound
    from google.cloud import secretmanager

    ref = connexion.get("secret_ref") or ""
    if "/secrets/gsc-" not in ref:
        return
    try:
        if not chez_google:
            secretmanager.SecretManagerServiceClient().delete_secret(name=ref)
            return
        jeton = lire_jeton(ref, str(connexion["id"]), cle_kms)
        req = urllib.request.Request(  # noqa: S310 (URL fixe https)
            "https://oauth2.googleapis.com/revoke",
            data=urllib.parse.urlencode({"token": jeton}).encode(),
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=30).close()  # noqa: S310
        except urllib.error.HTTPError as e:
            # 400 (invalid_token) : déjà révoqué ou expiré. Toute autre erreur est levée :
            # le secret est conservé et la purge reprendra la révocation au passage suivant.
            if e.code != 400:
                raise
        secretmanager.SecretManagerServiceClient().delete_secret(name=ref)
    except NotFound:
        pass
