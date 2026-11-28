"""Base PostgreSQL éphémère pour les tests des politiques RLS.

Variable ``VLI_TEST_DATABASE_URL`` : URL d'une base vide dédiée aux tests (superutilisateur).
Si elle est absente, les tests sont ignorés, sauf si ``VLI_EXIGER_DB=1`` (CI) : ils échouent.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")

ICI = Path(__file__).resolve().parent
MIGRATIONS = sorted((ICI.parent / "migrations").glob("*.sql"))


@pytest.fixture(scope="session")
def db_url() -> str:
    url = os.environ.get("VLI_TEST_DATABASE_URL")
    if not url:
        if os.environ.get("VLI_EXIGER_DB") == "1":
            pytest.fail("VLI_TEST_DATABASE_URL est requis")
        pytest.skip("VLI_TEST_DATABASE_URL absent : tests RLS ignorés")
    return url


@pytest.fixture()
def db(db_url: str) -> Iterator[psycopg.Connection]:
    """Schéma recréé à chaque test : base propre et indépendante."""
    with psycopg.connect(db_url, autocommit=True) as admin:
        admin.execute("drop schema if exists public cascade")
        admin.execute("drop schema if exists auth cascade")
        admin.execute("create schema public")
        admin.execute((ICI / "auth_shim.sql").read_text())
        for m in MIGRATIONS:
            admin.execute(m.read_text())
    with psycopg.connect(db_url) as conn:
        yield conn


def creer_utilisateur(db: psycopg.Connection) -> str:
    uid = str(uuid.uuid4())
    db.execute("insert into auth.users(id, email) values (%s, %s)", (uid, f"{uid}@test.invalid"))
    return uid


def en_tant_que(db: psycopg.Connection, uid: str | None) -> None:
    """Bascule la transaction courante sur le rôle d'un utilisateur connecté (ou anonyme)."""
    db.execute("reset role")
    if uid is None:
        db.execute("set local role anon")
        db.execute("select set_config('request.jwt.claim.sub', '', true)")
    else:
        db.execute("set local role authenticated")
        db.execute("select set_config('request.jwt.claim.sub', %s, true)", (uid,))
