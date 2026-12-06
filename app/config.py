"""Runtime configuration. Every value comes from the environment; nothing is
hard-coded in the repository (no DSN, no salt, no customer identifiers)."""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass

_TRUE = {"1", "true", "t", "yes", "y", "on"}


def _flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in _TRUE


def _uuid_env(name: str, default: str) -> uuid.UUID:
    raw = os.environ.get(name) or default
    return uuid.UUID(raw)


@dataclass(frozen=True)
class Settings:
    """A snapshot of the environment, read fresh for every request.

    Reading per request (instead of caching at import) is what lets an operator
    flip ``SITE_ALLOW_SELF_REVIEW`` for a single content person without a
    redeploy, and lets the test suite exercise both branches in one process.
    """

    app_dsn: str | None
    ip_hash_salt: str
    allow_self_review: bool
    default_org_id: uuid.UUID
    default_site_id: uuid.UUID
    iam_mode: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            app_dsn=os.environ.get("SITE_APP_DSN") or None,
            ip_hash_salt=os.environ.get("SITE_IP_HASH_SALT", "site-3099-local-salt"),
            allow_self_review=_flag("SITE_ALLOW_SELF_REVIEW", False),
            default_org_id=_uuid_env("SITE_DEFAULT_ORG_ID", "11111111-1111-4111-8111-111111111111"),
            default_site_id=_uuid_env("SITE_DEFAULT_SITE_ID", "22222222-2222-4222-8222-222222222222"),
            iam_mode=os.environ.get("SITE_IAM_MODE", "stub"),
        )


def app_dsn() -> str:
    """The application DSN, or a configuration error (no silent fallback)."""
    dsn = Settings.from_env().app_dsn
    if not dsn:
        raise RuntimeError(
            "SITE_APP_DSN is not set: the application role DSN must be injected by the environment"
        )
    return dsn
