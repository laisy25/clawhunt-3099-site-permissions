"""Database wiring.

The engine is created lazily from ``SITE_APP_DSN`` so importing the package
never touches the network and so a test process can point it at a throw-away
cluster.  The application role is *not* the table owner: it gets DML on the
business tables and only SELECT/INSERT on ``site_audit_log`` (see the
migration and docs/permission-matrix.md).
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .config import app_dsn

_engines: dict[str, Engine] = {}


def engine_for(dsn: str) -> Engine:
    engine = _engines.get(dsn)
    if engine is None:
        engine = create_engine(dsn, pool_pre_ping=True, future=True)
        _engines[dsn] = engine
    return engine


def get_engine() -> Engine:
    return engine_for(app_dsn())


def session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, future=True)


def get_db() -> Iterator[Session]:
    """One transaction per request: commit on success, roll back on error."""
    db = session_factory()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def reset_engine_cache() -> None:
    """Test hook: drop pooled connections (used when a test cluster restarts)."""
    for engine in _engines.values():
        engine.dispose()
    _engines.clear()
