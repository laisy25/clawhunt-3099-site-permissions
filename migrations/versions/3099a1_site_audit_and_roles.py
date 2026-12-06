"""3099a1 — site content tables, role/permission seed tables, append-only audit log.

Revision ID: 3099a1
Revises:
Create Date: 2026-12-06
"""

from __future__ import annotations

import os
import re

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "3099a1"
down_revision = None
branch_labels = None
depends_on = None

APP_ROLE_ENV = "SITE_APP_DB_ROLE"
DEFAULT_APP_ROLE = "site3099_app"

ROLE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

BUSINESS_TABLES = (
    "site_page",
    "site_page_version",
    "site_media",
    "site_visit_slot",
    "site_lead",
    "site_application",
    "site_privacy_policy",
)
READONLY_TABLES = ("site_role", "site_permission", "site_role_permission")
AUDIT_TABLE = "site_audit_log"


def _uuid() -> postgresql.UUID:
    return postgresql.UUID(as_uuid=True)


def _ts(nullable: bool = False) -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=nullable
    )


def _audit_columns() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", _uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    # ---- role / permission catalog (mirrors app/permissions.py) ----------
    op.create_table(
        "site_role",
        sa.Column("name", sa.String(40), primary_key=True),
        sa.Column("description", sa.String(200), nullable=False),
    )
    op.create_table(
        "site_permission",
        sa.Column("name", sa.String(80), primary_key=True),
        sa.Column("description", sa.String(200), nullable=False),
    )
    op.create_table(
        "site_role_permission",
        sa.Column(
            "role_name",
            sa.String(40),
            sa.ForeignKey("site_role.name", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "permission_name",
            sa.String(80),
            sa.ForeignKey("site_permission.name", ondelete="CASCADE"),
            primary_key=True,
        ),
    )

    # ---- content ---------------------------------------------------------
    op.create_table(
        "site_page",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("org_id", _uuid(), nullable=False),
        sa.Column("site_id", _uuid(), nullable=False),
        sa.Column("slug", sa.String(120), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("current_version_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("published_version_no", sa.Integer(), nullable=True),
        *_audit_columns(),
        sa.CheckConstraint(
            "status IN ('draft','in_review','approved','rejected','published')",
            name="ck_site_page_status",
        ),
    )
    op.create_index(
        "uq_site_page_slug_live",
        "site_page",
        ["org_id", "site_id", "slug"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_site_page_org_site", "site_page", ["org_id", "site_id"])

    op.create_table(
        "site_page_version",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("org_id", _uuid(), nullable=False),
        sa.Column("site_id", _uuid(), nullable=False),
        sa.Column("page_id", _uuid(), sa.ForeignKey("site_page.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body_md", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("submitted_by", _uuid(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by", _uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        *_audit_columns(),
        sa.UniqueConstraint("page_id", "version_no", name="uq_site_page_version_no"),
        sa.CheckConstraint(
            "status IN ('draft','submitted','approved','rejected','published','superseded')",
            name="ck_site_page_version_status",
        ),
    )
    op.create_index("ix_site_page_version_page", "site_page_version", ["page_id", "version_no"])

    op.create_table(
        "site_media",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("org_id", _uuid(), nullable=False),
        sa.Column("site_id", _uuid(), nullable=False),
        sa.Column("page_id", _uuid(), sa.ForeignKey("site_page.id", ondelete="SET NULL"), nullable=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.String(255), nullable=False),
        *_audit_columns(),
    )

    op.create_table(
        "site_visit_slot",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("org_id", _uuid(), nullable=False),
        sa.Column("site_id", _uuid(), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("is_open", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        *_audit_columns(),
    )

    op.create_table(
        "site_lead",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("org_id", _uuid(), nullable=False),
        sa.Column("site_id", _uuid(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("company", sa.String(200), nullable=False),
        sa.Column("contact_hash", sa.String(64), nullable=False),
        sa.Column("source", sa.String(40), nullable=False, server_default="website_form"),
        sa.Column("sync_status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        *_audit_columns(),
        sa.CheckConstraint(
            "sync_status IN ('pending','syncing','synced','failed')",
            name="ck_site_lead_sync_status",
        ),
    )

    op.create_table(
        "site_application",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("org_id", _uuid(), nullable=False),
        sa.Column("site_id", _uuid(), nullable=False),
        sa.Column("applicant_name", sa.String(120), nullable=False),
        sa.Column("applicant_email_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("note", sa.Text(), nullable=True),
        *_audit_columns(),
    )

    op.create_table(
        "site_privacy_policy",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("org_id", _uuid(), nullable=False),
        sa.Column("site_id", _uuid(), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("content_md", sa.Text(), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        *_audit_columns(),
        sa.UniqueConstraint("org_id", "site_id", "version", name="uq_privacy_policy_version"),
    )

    # ---- append-only audit log ------------------------------------------
    op.create_table(
        AUDIT_TABLE,
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("org_id", _uuid(), nullable=False),
        sa.Column("site_id", _uuid(), nullable=False),
        sa.Column("actor_id", _uuid(), nullable=False),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("target_type", sa.String(40), nullable=False),
        sa.Column("target_id", _uuid(), nullable=False),
        sa.Column("before_hash", sa.String(64), nullable=True),
        sa.Column("after_hash", sa.String(64), nullable=True),
        sa.Column("ip_hash", sa.String(64), nullable=False),
        sa.Column("self_review", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("detail", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_site_audit_log_org_created", AUDIT_TABLE, ["org_id", "created_at"])
    op.create_index("ix_site_audit_log_target", AUDIT_TABLE, ["target_type", "target_id"])

    # Even the owner cannot rewrite history: UPDATE/DELETE raise instead of
    # silently succeeding.  The application role is additionally stripped of
    # the ACL privilege below, so an app account gets SQLSTATE 42501 from the
    # privilege check (before this trigger is reached).
    op.execute(
        """
        CREATE FUNCTION site_audit_log_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'site_audit_log is append-only: % is not permitted', TG_OP
                USING ERRCODE = 'P0001';
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_site_audit_log_append_only
        BEFORE UPDATE OR DELETE ON site_audit_log
        FOR EACH ROW EXECUTE FUNCTION site_audit_log_append_only()
        """
    )

    _apply_privileges()


def _app_role() -> str:
    role = os.environ.get(APP_ROLE_ENV, DEFAULT_APP_ROLE).strip() or DEFAULT_APP_ROLE
    if not ROLE_NAME_RE.match(role):
        raise SystemExit(f"{APP_ROLE_ENV} must be a plain identifier, got {role!r}")
    return role


def _apply_privileges() -> None:
    """Grant the runtime role exactly what the application needs.

    The audit table gets SELECT and INSERT only; UPDATE, DELETE, TRUNCATE,
    REFERENCES and TRIGGER are revoked explicitly (not just "not granted"), so
    a later blanket grant on all tables cannot silently widen it.
    """
    role = _app_role()
    conn = op.get_bind()
    exists = conn.execute(
        sa.text("SELECT 1 FROM pg_roles WHERE rolname = :name"), {"name": role}
    ).scalar()
    if not exists:
        # Migration-only environments (CI) may not have the runtime role yet.
        return

    quoted = f'"{role}"'
    conn.execute(sa.text(f"GRANT USAGE ON SCHEMA public TO {quoted}"))
    conn.execute(
        sa.text(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON "
            + ", ".join(BUSINESS_TABLES)
            + f" TO {quoted}"
        )
    )
    conn.execute(sa.text(f"GRANT SELECT, INSERT ON {AUDIT_TABLE} TO {quoted}"))
    conn.execute(
        sa.text(
            f"REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON {AUDIT_TABLE} FROM {quoted}"
        )
    )
    conn.execute(sa.text(f"REVOKE ALL ON {AUDIT_TABLE} FROM PUBLIC"))
    conn.execute(sa.text("GRANT SELECT ON " + ", ".join(READONLY_TABLES) + f" TO {quoted}"))


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_site_audit_log_append_only ON site_audit_log")
    op.execute("DROP FUNCTION IF EXISTS site_audit_log_append_only()")
    for table in (
        AUDIT_TABLE,
        "site_privacy_policy",
        "site_application",
        "site_lead",
        "site_visit_slot",
        "site_media",
        "site_page_version",
        "site_page",
        "site_role_permission",
        "site_permission",
        "site_role",
    ):
        op.drop_table(table)
