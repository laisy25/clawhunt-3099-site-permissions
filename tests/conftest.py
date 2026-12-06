"""Test bootstrap.

The suite runs against a *real* PostgreSQL 16 cluster (no SQLite stand-in):
the audit-privilege acceptance criterion is about database grants, so mocking
the database would test nothing.  ``scripts/bootstrap_db.py`` creates the two
roles, the database, runs the Alembic migration and seeds the role matrix.

Connection targets can be overridden with:

    SITE_TEST_PG_HOST / SITE_TEST_PG_PORT
    SITE_TEST_ADMIN_DSN      (superuser DSN; default postgres@127.0.0.1:55471/postgres)
    SITE_TEST_APP_DSN        (runtime DSN; default site3099_app@127.0.0.1:55471/site3099)
    SITE_TEST_SKIP_BOOTSTRAP=1   (use an already provisioned database)
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

HOST = os.environ.get("SITE_TEST_PG_HOST", "127.0.0.1")
PORT = os.environ.get("SITE_TEST_PG_PORT", "55471")
DATABASE = "site3099"
OWNER_ROLE = "site3099_owner"
APP_ROLE = "site3099_app"

ADMIN_DSN = os.environ.get(
    "SITE_TEST_ADMIN_DSN", f"postgresql+psycopg://postgres@{HOST}:{PORT}/postgres"
)


def _role_dsn(role: str) -> str:
    url = make_url(ADMIN_DSN)
    if not url.drivername.endswith("+psycopg"):
        url = url.set(drivername="postgresql+psycopg")
    return url.set(username=role, password=None, database=DATABASE).render_as_string(
        hide_password=False
    )


APP_DSN = os.environ.get("SITE_TEST_APP_DSN") or _role_dsn(APP_ROLE)
OWNER_DSN = _role_dsn(OWNER_ROLE)

DATA_TABLES = (
    "site_audit_log",
    "site_privacy_policy",
    "site_application",
    "site_lead",
    "site_visit_slot",
    "site_media",
    "site_page_version",
    "site_page",
)


def pytest_configure(config: pytest.Config) -> None:
    os.environ["SITE_APP_DSN"] = APP_DSN
    os.environ["SITE_IP_HASH_SALT"] = "unit-test-salt-3099"
    os.environ["SITE_ALLOW_SELF_REVIEW"] = "false"
    os.environ["SITE_IAM_MODE"] = "stub"
    os.environ.setdefault("SITE_DEFAULT_ORG_ID", "11111111-1111-4111-8111-111111111111")
    os.environ.setdefault("SITE_DEFAULT_SITE_ID", "22222222-2222-4222-8222-222222222222")


@pytest.fixture(scope="session", autouse=True)
def provisioned_database() -> None:
    if os.environ.get("SITE_TEST_SKIP_BOOTSTRAP") != "1":
        proc = subprocess.run(
            [
                sys.executable,
                "scripts/bootstrap_db.py",
                "--admin-dsn",
                ADMIN_DSN,
                "--reset",
            ],
            cwd=str(REPO),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            raise AssertionError(
                "bootstrap_db.py failed\nSTDOUT:\n"
                + proc.stdout
                + "\nSTDERR:\n"
                + proc.stderr
            )
    from app.db import reset_engine_cache

    reset_engine_cache()
    yield


@pytest.fixture(scope="session")
def owner_engine():
    engine = create_engine(OWNER_DSN, future=True)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_dsn() -> str:
    return APP_DSN


@pytest.fixture(scope="session")
def owner_dsn() -> str:
    return OWNER_DSN


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def clean_tables(owner_engine) -> None:
    with owner_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {', '.join(DATA_TABLES)} RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture()
def owner_session(owner_engine):
    with Session(owner_engine) as session:
        yield session
