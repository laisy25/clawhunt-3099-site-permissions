"""IAM seam for the site back office.

The ticket depends on S2-IAM (identity, roles, data scope).  Until that module
is integrated this file is the interface stub: the caller identity and roles
arrive as headers, which is exactly the shape the S2-IAM client will return
(``actor_id``, ``roles``, ``org_id``, ``site_id``).  ``resolve_principal`` is
the single place to replace when wiring the real module; the rest of the
application only sees :class:`SitePrincipal`.

Header contract (documented in README and docs/permission-matrix.md):
    X-Actor-Id    required, UUID of the operator
    X-Actor-Roles comma separated subset of site_editor / site_reviewer / site_admin
    X-Org-Id      optional, defaults to SITE_DEFAULT_ORG_ID
    X-Site-Id     optional, defaults to SITE_DEFAULT_SITE_ID
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, Request

from .config import Settings

ROLE_NAMES = frozenset({"site_editor", "site_reviewer", "site_admin"})


def _uuid_header(request: Request, name: str) -> uuid.UUID:
    raw = (request.headers.get(name) or "").strip()
    if not raw:
        raise HTTPException(
            status_code=401,
            detail={"code": "authentication_required", "header": name},
        )
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=401,
            detail={"code": "invalid_actor", "header": name, "value": raw[:64]},
        ) from exc


def _optional_uuid_header(request: Request, name: str, default: uuid.UUID) -> uuid.UUID:
    raw = (request.headers.get(name) or "").strip()
    if not raw:
        return default
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_scope_header", "header": name, "value": raw[:64]},
        ) from exc


def client_ip(request: Request) -> str:
    forwarded = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


def resolve_principal(request: Request, settings: Settings):
    # Imported here to keep the module import graph acyclic.
    from .permissions import SitePrincipal

    if settings.iam_mode not in {"stub", "table"}:
        raise HTTPException(
            status_code=500,
            detail={"code": "iam_mode_unsupported", "mode": settings.iam_mode},
        )

    actor_id = _uuid_header(request, "X-Actor-Id")
    raw_roles = (request.headers.get("X-Actor-Roles") or "").strip()
    roles = frozenset(r.strip() for r in raw_roles.split(",") if r.strip())
    if not roles:
        raise HTTPException(status_code=403, detail={"code": "role_required"})
    unknown = roles - ROLE_NAMES
    if unknown:
        raise HTTPException(
            status_code=403,
            detail={"code": "unknown_role", "roles": sorted(unknown)},
        )

    return SitePrincipal(
        actor_id=actor_id,
        roles=roles,
        org_id=_optional_uuid_header(request, "X-Org-Id", settings.default_org_id),
        site_id=_optional_uuid_header(request, "X-Site-Id", settings.default_site_id),
        ip=client_ip(request),
        settings=settings,
    )
