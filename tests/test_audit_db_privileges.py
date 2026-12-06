"""Acceptance 4 — the application database account cannot UPDATE site_audit_log.

This is a database property, not an application convention: the migration
grants the runtime role SELECT/INSERT on ``site_audit_log`` and explicitly
revokes UPDATE/DELETE/TRUNCATE.  The tests below connect as that role
(``site3099_app``) and expect SQLSTATE ``42501`` (insufficient_privilege) — the
privilege check happens before row triggers, so this proves the grant, not just
the append-only trigger.  A separate test shows the trigger also stops the table
owner from rewriting history.
"""

from __future__ import annotations

import uuid

import psycopg
import pytest

from helpers import audit_count, create_page, editor_headers

APP_ROLE = "site3099_app"
SQLSTATE_INSUFFICIENT_PRIVILEGE = "42501"
SQLSTATE_RAISE_EXCEPTION = "P0001"


def _libpq(dsn: str) -> str:
    return dsn.replace("postgresql+psycopg://", "postgresql://", 1)


def _connect(dsn: str) -> psycopg.Connection:
    conn = psycopg.connect(_libpq(dsn), autocommit=True)
    return conn


def _seed_one_audit_row(client) -> None:
    create_page(client, slug="privilege-audit-seed", title="审计权限种子")


def test_application_role_is_not_the_owner(app_dsn: str) -> None:
    with _connect(app_dsn) as conn:
        current_user = conn.execute("SELECT current_user").fetchone()[0]
        owner = conn.execute(
            "SELECT tableowner FROM pg_tables WHERE tablename = 'site_audit_log'"
        ).fetchone()[0]
    assert current_user == APP_ROLE
    assert owner != APP_ROLE


def test_app_role_cannot_update_audit_log(app_dsn: str, client) -> None:
    _seed_one_audit_row(client)
    with _connect(app_dsn) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege) as excinfo:
            conn.execute("UPDATE site_audit_log SET action = 'tampered'")
    assert excinfo.value.sqlstate == SQLSTATE_INSUFFICIENT_PRIVILEGE
    assert "permission denied" in str(excinfo.value).lower()
    assert "site_audit_log" in str(excinfo.value)


def test_app_role_cannot_delete_audit_log(app_dsn: str, client) -> None:
    _seed_one_audit_row(client)
    with _connect(app_dsn) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege) as excinfo:
            conn.execute("DELETE FROM site_audit_log")
    assert excinfo.value.sqlstate == SQLSTATE_INSUFFICIENT_PRIVILEGE


def test_app_role_cannot_truncate_audit_log(app_dsn: str, client) -> None:
    _seed_one_audit_row(client)
    with _connect(app_dsn) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege) as excinfo:
            conn.execute("TRUNCATE site_audit_log")
    assert excinfo.value.sqlstate == SQLSTATE_INSUFFICIENT_PRIVILEGE


def test_app_role_privilege_matrix(app_dsn: str) -> None:
    with _connect(app_dsn) as conn:
        privileges = {
            row[0]
            for row in conn.execute(
                """
                SELECT privilege_type
                FROM information_schema.role_table_grants
                WHERE table_name = 'site_audit_log' AND grantee = current_user
                """
            ).fetchall()
        }
        has_update = conn.execute(
            "SELECT has_table_privilege(current_user, 'site_audit_log', 'UPDATE')"
        ).fetchone()[0]
        has_delete = conn.execute(
            "SELECT has_table_privilege(current_user, 'site_audit_log', 'DELETE')"
        ).fetchone()[0]
    assert privileges <= {"SELECT", "INSERT"}, f"unexpected audit grants: {privileges}"
    assert {"SELECT", "INSERT"} <= privileges
    assert has_update is False
    assert has_delete is False


def test_app_role_keeps_dml_on_business_tables(app_dsn: str) -> None:
    with _connect(app_dsn) as conn:
        for table in ("site_page", "site_page_version", "site_lead", "site_visit_slot"):
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                granted = conn.execute(
                    "SELECT has_table_privilege(current_user, %s, %s)", (table, privilege)
                ).fetchone()[0]
                assert granted is True, f"{table} lost {privilege}"


def test_app_role_can_still_insert_audit_rows(app_dsn: str) -> None:
    with _connect(app_dsn) as conn:
        conn.execute(
            """
            INSERT INTO site_audit_log
                (id, org_id, site_id, actor_id, action, target_type, target_id, ip_hash)
            VALUES (%s, %s, %s, %s, 'site.probe', 'site_probe', %s, %s)
            """,
            (
                uuid.uuid4(),
                uuid.UUID("11111111-1111-4111-8111-111111111111"),
                uuid.UUID("22222222-2222-4222-8222-222222222222"),
                uuid.UUID("aaaaaaaa-0000-4000-8000-000000000001"),
                uuid.uuid4(),
                "0" * 64,
            ),
        )
        count = conn.execute("SELECT count(*) FROM site_audit_log").fetchone()[0]
    assert count == 1


def test_blocked_update_leaves_rows_untouched(app_dsn: str, owner_engine, client) -> None:
    _seed_one_audit_row(client)
    baseline = audit_count(owner_engine)
    with _connect(app_dsn) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE site_audit_log SET self_review = true")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM site_audit_log")
    assert audit_count(owner_engine) == baseline


def test_owner_update_is_blocked_by_the_append_only_trigger(owner_dsn: str, client) -> None:
    _seed_one_audit_row(client)
    with _connect(owner_dsn) as conn:
        with pytest.raises(psycopg.errors.RaiseException) as excinfo:
            conn.execute("UPDATE site_audit_log SET action = 'owner tampering'")
    assert excinfo.value.sqlstate == SQLSTATE_RAISE_EXCEPTION
    assert "append-only" in str(excinfo.value)


def test_owner_delete_is_blocked_by_the_append_only_trigger(owner_dsn: str, client) -> None:
    _seed_one_audit_row(client)
    with _connect(owner_dsn) as conn:
        with pytest.raises(psycopg.errors.RaiseException) as excinfo:
            conn.execute("DELETE FROM site_audit_log")
    assert excinfo.value.sqlstate == SQLSTATE_RAISE_EXCEPTION


def test_public_has_no_privileges_on_audit_log(owner_engine) -> None:
    from sqlalchemy import text

    with owner_engine.connect() as conn:
        grants = conn.execute(
            text(
                "SELECT grantee, privilege_type FROM information_schema.role_table_grants"
                " WHERE table_name = 'site_audit_log' AND grantee = 'PUBLIC'"
            )
        ).fetchall()
    assert grants == []
