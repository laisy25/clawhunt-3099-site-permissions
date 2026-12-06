"""Alembic environment.

Two DSNs matter here:

* ``SITE_ADMIN_DSN`` — the migration owner (creates objects, grants/revokes);
* ``SITE_APP_DB_ROLE`` — the runtime role that gets SELECT/INSERT only on
  ``site_audit_log``.  The migration grants to it when it exists in the target
  cluster and is a no-op otherwise (migration-only CI runs without the role).
"""

from __future__ import annotations

import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models import Base  # noqa: E402

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _dsn() -> str:
    dsn = os.environ.get("SITE_ADMIN_DSN") or config.get_main_option("sqlalchemy.url") or ""
    if not dsn:
        raise SystemExit("SITE_ADMIN_DSN is required to run migrations")
    return dsn


def run_migrations_offline() -> None:
    context.configure(
        url=_dsn(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(_dsn(), poolclass=pool.NullPool, future=True)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
