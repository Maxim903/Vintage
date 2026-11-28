"""Stockage brut immuable (GCS en production, répertoire local en développement).

Écriture unique : réécrire un objet existant n'est accepté que si le contenu est
identique (rejeu idempotent) ; un contenu différent lève ``ObjetDejaPresent``.
"""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class ObjetDejaPresent(RuntimeError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_fichier(chemin: Path) -> str:
    h = hashlib.sha256()
    with chemin.open("rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


class StockageBrut(Protocol):
    def ecrire(self, chemin: str, data: bytes) -> str:
        """Écrit une seule fois ; renvoie l'URI de l'objet."""
        ...

    def ecrire_fichier(self, chemin: str, source: Path) -> str:
        """Comme ``ecrire``, en flux depuis un fichier local."""
        ...

    def lire(self, chemin: str) -> bytes: ...


def _verifier_chemin(chemin: str) -> str:
    if chemin.startswith("/") or ".." in chemin.split("/"):
        raise ValueError(f"Chemin invalide : {chemin!r}")
    return chemin


@dataclass
class StockageLocal:
    racine: Path

    def ecrire(self, chemin: str, data: bytes) -> str:
        p = self.racine / _verifier_chemin(chemin)
        if p.exists():
            if sha256(p.read_bytes()) != sha256(data):
                raise ObjetDejaPresent(chemin)
            return p.as_uri()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p.as_uri()

    def ecrire_fichier(self, chemin: str, source: Path) -> str:
        p = self.racine / _verifier_chemin(chemin)
        if p.exists():
            if sha256_fichier(p) != sha256_fichier(source):
                raise ObjetDejaPresent(chemin)
            return p.as_uri()
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, p)
        return p.as_uri()

    def lire(self, chemin: str) -> bytes:
        return (self.racine / _verifier_chemin(chemin)).read_bytes()


class StockageGcs:
    def __init__(self, bucket: str):
        from google.cloud import storage  # dépendance optionnelle « gcp »

        self.bucket_name = bucket
        self.bucket = storage.Client().bucket(bucket)

    def ecrire(self, chemin: str, data: bytes) -> str:
        from google.api_core.exceptions import PreconditionFailed

        blob = self.bucket.blob(_verifier_chemin(chemin))
        try:
            blob.upload_from_string(data, if_generation_match=0)  # échoue si l'objet existe
        except PreconditionFailed:
            blob.reload()
            existant = blob.download_as_bytes()
            if sha256(existant) != sha256(data):
                raise ObjetDejaPresent(chemin) from None
        return f"gs://{self.bucket_name}/{chemin}"

    def ecrire_fichier(self, chemin: str, source: Path) -> str:
        from google.api_core.exceptions import PreconditionFailed

        empreinte = sha256_fichier(source)
        blob = self.bucket.blob(_verifier_chemin(chemin))
        blob.metadata = {"sha256": empreinte}  # écrit avec l'objet, dans la même requête
        try:
            blob.upload_from_filename(str(source), if_generation_match=0)
        except PreconditionFailed:
            blob.reload()
            if (blob.metadata or {}).get("sha256") != empreinte:
                raise ObjetDejaPresent(chemin) from None
        return f"gs://{self.bucket_name}/{chemin}"

    def lire(self, chemin: str) -> bytes:
        return bytes(self.bucket.blob(_verifier_chemin(chemin)).download_as_bytes())
