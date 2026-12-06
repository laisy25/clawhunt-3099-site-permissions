"""Provision the site back office database.

    python scripts/bootstrap_db.py --admin-dsn postgresql://postgres@127.0.0.1:55471/postgres --reset

Creates:

* ``site3099_owner``   — migration owner (owns the tables)
* ``site3099_app``     — runtime role (DML on business tables, SELECT/INSERT on
  ``site_audit_log`` only)
* ``site3099``         — the application database
* the schema (Alembic ``upgrade head``) and the role/permission seed

The admin DSN is the only privileged credential and is never written to disk.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import psycopg
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.seed import seed_roles  # noqa: E402

DEFAULT_OWNER_ROLE = "site3099_owner"
DEFAULT_APP_ROLE = "site3099_app"
DEFAULT_DATABASE = "site3099"


def libpq(dsn: str) -> str:
    """psycopg accepts a libpq URL, not SQLAlchemy's ``+psycopg`` dialect tag."""
    return dsn.replace("postgresql+psycopg://", "postgresql://", 1)


def connect_admin(admin_dsn: str, database: str | None = None) -> psycopg.Connection:
    url = make_url(admin_dsn)
    if database is not None:
        url = url.set(database=database)
    conn = psycopg.connect(libpq(url.render_as_string(hide_password=False)), autocommit=True)
    return conn


def ensure_role(conn: psycopg.Connection, role: str) -> None:
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
    if not exists:
        conn.execute(f'CREATE ROLE "{role}" LOGIN')


def ensure_database(conn: psycopg.Connection, database: str, owner: str, reset: bool) -> None:
    if reset:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
            (database,),
        )
        conn.execute(f'DROP DATABASE IF EXISTS "{database}"')
    exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,)).fetchone()
    if not exists:
        conn.execute(f'CREATE DATABASE "{database}" OWNER "{owner}"')


def role_url(admin_dsn: str, database: str, role: str) -> URL:
    url = make_url(admin_dsn)
    if not url.drivername.endswith("+psycopg"):
        url = url.set(drivername="postgresql+psycopg")
    return url.set(database=database, username=role, password=None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="provision the site back office database")
    parser.add_argument("--admin-dsn", default=os.environ.get("SITE_TEST_ADMIN_DSN", ""))
    parser.add_argument("--owner-role", default=DEFAULT_OWNER_ROLE)
    parser.add_argument("--app-role", default=DEFAULT_APP_ROLE)
    parser.add_argument("--database", default=DEFAULT_DATABASE)
    parser.add_argument("--reset", action="store_true", help="drop and recreate the database")
    parser.add_argument("--seed", action="store_true", default=True)
    args = parser.parse_args(argv)

    if not args.admin_dsn:
        print("error: --admin-dsn or SITE_TEST_ADMIN_DSN is required", file=sys.stderr)
        return 2

    admin = connect_admin(args.admin_dsn)
    try:
        ensure_role(admin, args.owner_role)
        ensure_role(admin, args.app_role)
        ensure_database(admin, args.database, args.owner_role, reset=args.reset)
    finally:
        admin.close()

    owner_url = role_url(args.admin_dsn, args.database, args.owner_role)
    os.environ["SITE_ADMIN_DSN"] = owner_url.render_as_string(hide_password=False)
    os.environ["SITE_APP_DB_ROLE"] = args.app_role

    # Migrations run in a subprocess so the Alembic environment is pristine.
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(REPO),
        env={**os.environ},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    print(proc.stdout.strip())
    if proc.returncode != 0:
        print(proc.stderr.strip(), file=sys.stderr)
        return proc.returncode

    engine = create_engine(owner_url.render_as_string(hide_password=False), future=True)
    with Session(engine) as session:
        session.execute(text("SELECT 1"))
        if args.seed:
            seed_roles(session)
    engine.dispose()

    print(f"provisioned database={args.database} owner={args.owner_role} app_role={args.app_role}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
