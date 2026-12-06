"""Write the database evidence files: version, schema DDL and privilege proofs.

    SITE_APP_DSN=... SITE_ADMIN_DSN=... python scripts/dump_evidence.py

``pg-version.txt``   server version/encoding/roles
``pg-ddl.sql``       schema-only dump, including the audit-table ACL and trigger
``privileges.txt``   grants as seen by the application role, plus the two
                     refusal proofs (ACL for the app role, trigger for the owner)
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

import psycopg
from sqlalchemy import create_engine, text

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def libpq(dsn: str) -> str:
    return dsn.replace("postgresql+psycopg://", "postgresql://", 1)


def sqlalchemy_owner_url(admin_dsn: str) -> str:
    from sqlalchemy.engine import make_url

    url = make_url(admin_dsn)
    if not url.drivername.endswith("+psycopg"):
        url = url.set(drivername="postgresql+psycopg")
    return url.render_as_string(hide_password=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default=str(REPO / "evidence"))
    parser.add_argument("--pg-dump", default=os.environ.get("PG_DUMP") or shutil.which("pg_dump"))
    args = parser.parse_args(argv)

    app_dsn = os.environ["SITE_APP_DSN"]
    owner_dsn = os.environ["SITE_ADMIN_DSN"]
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    version_lines = []
    with psycopg.connect(libpq(owner_dsn)) as conn:
        rows = conn.execute(
            "SELECT version(), current_database(), current_setting('server_version'),"
            " current_setting('server_encoding'), current_setting('TimeZone')"
        ).fetchone()
        version_lines.append(f"version: {rows[0]}")
        version_lines.append(f"database: {rows[1]}")
        version_lines.append(f"server_version: {rows[2]}")
        version_lines.append(f"server_encoding: {rows[3]}")
        version_lines.append(f"timezone: {rows[4]}")
        roles = conn.execute(
            "SELECT rolname, rolcanlogin, rolsuper FROM pg_roles"
            " WHERE rolname IN ('site3099_owner', 'site3099_app') ORDER BY rolname"
        ).fetchall()
        version_lines.append("roles:")
        for name, can_login, is_super in roles:
            version_lines.append(f"  {name}: login={can_login} superuser={is_super}")
    (out / "pg-version.txt").write_text("\n".join(version_lines) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {out / 'pg-version.txt'}")

    if not args.pg_dump:
        print("pg_dump not found; skipping pg-ddl.sql", file=sys.stderr)
    else:
        from sqlalchemy.engine import make_url

        url = make_url(owner_dsn)
        env = {**os.environ, "PGPASSWORD": url.password or ""}
        proc = subprocess.run(
            [
                args.pg_dump,
                "-h",
                url.host or "127.0.0.1",
                "-p",
                str(url.port or 5432),
                "-U",
                url.username or "postgres",
                "-d",
                url.database or "site3099",
                "--schema-only",
                "--no-owner",
            ],
            capture_output=True,
            env=env,
        )
        if proc.returncode != 0:
            print(proc.stderr.decode("utf-8", "replace"), file=sys.stderr)
            return proc.returncode
        (out / "pg-ddl.sql").write_bytes(proc.stdout)
        print(f"wrote {out / 'pg-ddl.sql'} ({len(proc.stdout)} bytes)")

    lines = ["== grants on site_audit_log as seen by the application role =="]
    with psycopg.connect(libpq(app_dsn), autocommit=True) as conn:
        current = conn.execute("SELECT current_user").fetchone()[0]
        lines.append(f"current_user: {current}")
        for table in ("site_audit_log", "site_page", "site_lead", "site_visit_slot"):
            grants = [
                row[0]
                for row in conn.execute(
                    "SELECT privilege_type FROM information_schema.role_table_grants"
                    " WHERE table_name = %s AND grantee = current_user ORDER BY privilege_type",
                    (table,),
                ).fetchall()
            ]
            lines.append(f"{table}: {','.join(grants)}")
        lines.append("")
        lines.append("== has_table_privilege(current_user, 'site_audit_log', <priv>) ==")
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            granted = conn.execute(
                "SELECT has_table_privilege(current_user, 'site_audit_log', %s)", (privilege,)
            ).fetchone()[0]
            lines.append(f"{privilege}: {granted}")
        lines.append("")
        lines.append("== runtime probe as the application role ==")
        for statement in (
            "UPDATE site_audit_log SET action = 'tampered' WHERE true",
            "DELETE FROM site_audit_log WHERE true",
            "TRUNCATE site_audit_log",
        ):
            try:
                conn.execute(statement)
                lines.append(f"{statement.split()[0]}: UNEXPECTED SUCCESS")
            except psycopg.errors.InsufficientPrivilege as exc:
                lines.append(
                    f"{statement.split()[0]}: {type(exc).__name__}"
                    f" sqlstate={exc.sqlstate} message={str(exc).strip()}"
                )

    lines.append("")
    lines.append("== owner probe (append-only trigger) ==")
    with psycopg.connect(libpq(owner_dsn), autocommit=True) as conn:
        try:
            conn.execute("UPDATE site_audit_log SET action = 'owner tampering' WHERE true")
            lines.append("owner UPDATE: UNEXPECTED SUCCESS")
        except psycopg.errors.RaiseException as exc:
            lines.append(
                f"owner UPDATE: {type(exc).__name__} sqlstate={exc.sqlstate}"
                f" message={str(exc).strip()}"
            )

    lines.append("")
    lines.append("== row count (audit trail grows by one per write) ==")
    engine = create_engine(owner_dsn, future=True)
    with engine.connect() as conn:
        lines.append(f"site_audit_log rows: {conn.execute(text('SELECT count(*) FROM site_audit_log')).scalar_one()}")
    engine.dispose()

    (out / "privileges.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {out / 'privileges.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
