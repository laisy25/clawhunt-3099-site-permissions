"""Roles, permission points and the ``require_site_permission(action)`` guard.

The three roles of this ticket live here as the single source of truth; the
``site_role`` / ``site_permission`` / ``site_role_permission`` tables seeded by
``app/seed.py`` are a provisionable copy of exactly this matrix, and
``tests/test_permission_matrix.py`` fails if the two ever diverge.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request

from .config import Settings
from .iam import resolve_principal

ROLE_EDITOR = "site_editor"
ROLE_REVIEWER = "site_reviewer"
ROLE_ADMIN = "site_admin"
ROLE_NAMES = frozenset({ROLE_EDITOR, ROLE_REVIEWER, ROLE_ADMIN})

ALL_ROLES = frozenset(ROLE_NAMES)
EDITOR_PLUS_ADMIN = frozenset({ROLE_EDITOR, ROLE_ADMIN})
REVIEWER_PLUS_ADMIN = frozenset({ROLE_REVIEWER, ROLE_ADMIN})
ADMIN_ONLY = frozenset({ROLE_ADMIN})


@dataclass(frozen=True)
class Action:
    name: str
    description: str
    roles: frozenset[str]


# Permission points of this ticket. Names are ``<domain>.<object>.<verb>`` and
# are the values that get seeded into the IAM module.
PERMISSIONS: dict[str, Action] = {
    "site.page.read": Action(
        "site.page.read", "查看官网页面与其版本", frozenset({ROLE_EDITOR, ROLE_REVIEWER, ROLE_ADMIN})
    ),
    "site.page.create": Action("site.page.create", "新建草稿页面", EDITOR_PLUS_ADMIN),
    "site.page.edit": Action("site.page.edit", "编辑草稿或已驳回版本", EDITOR_PLUS_ADMIN),
    "site.media.upload": Action("site.media.upload", "上传媒体素材", EDITOR_PLUS_ADMIN),
    "site.page.submit_review": Action(
        "site.page.submit_review", "提交版本进入审核", EDITOR_PLUS_ADMIN
    ),
    "site.page.approve": Action("site.page.approve", "审核通过版本", REVIEWER_PLUS_ADMIN),
    "site.page.reject": Action("site.page.reject", "审核驳回版本", REVIEWER_PLUS_ADMIN),
    "site.page.publish": Action("site.page.publish", "发布已通过版本", REVIEWER_PLUS_ADMIN),
    "site.page.rollback": Action("site.page.rollback", "回滚到历史版本", REVIEWER_PLUS_ADMIN),
    "site.visit_slot.configure": Action(
        "site.visit_slot.configure", "配置参观时段", ADMIN_ONLY
    ),
    "site.lead.retry": Action("site.lead.retry", "重试线索同步", ADMIN_ONLY),
    "site.application.delete": Action(
        "site.application.delete", "处理入会申请的删除", ADMIN_ONLY
    ),
    "site.privacy_policy.publish": Action(
        "site.privacy_policy.publish", "发布隐私政策版本", ADMIN_ONLY
    ),
    "site.audit.read": Action("site.audit.read", "查看操作审计流水", ADMIN_ONLY),
}

# Every write endpoint in this ticket, and the permission point it needs.
# ``tests/test_permission_matrix.py`` walks the live route table and fails when
# a route is missing here, so a new endpoint cannot ship unguarded.
ENDPOINT_ACTIONS: dict[tuple[str, str], str] = {
    ("POST", "/api/v1/site/pages"): "site.page.create",
    ("GET", "/api/v1/site/pages/{page_id}"): "site.page.read",
    ("PATCH", "/api/v1/site/pages/{page_id}"): "site.page.edit",
    ("POST", "/api/v1/site/pages/{page_id}/versions"): "site.page.edit",
    ("POST", "/api/v1/site/media"): "site.media.upload",
    ("POST", "/api/v1/site/pages/{page_id}/submit-review"): "site.page.submit_review",
    ("POST", "/api/v1/site/pages/{page_id}/versions/{version_no}/approve"): "site.page.approve",
    ("POST", "/api/v1/site/pages/{page_id}/versions/{version_no}/reject"): "site.page.reject",
    ("POST", "/api/v1/site/pages/{page_id}/publish"): "site.page.publish",
    ("POST", "/api/v1/site/pages/{page_id}/rollback"): "site.page.rollback",
    ("PUT", "/api/v1/site/visit-slots/{slot_id}"): "site.visit_slot.configure",
    ("POST", "/api/v1/site/leads/{lead_id}/retry"): "site.lead.retry",
    ("POST", "/api/v1/site/applications/{application_id}/delete"): "site.application.delete",
    ("POST", "/api/v1/site/privacy-policies"): "site.privacy_policy.publish",
    ("GET", "/api/v1/site/audit-logs"): "site.audit.read",
}

# Endpoints that intentionally need no permission point (liveness / docs).
PUBLIC_ENDPOINTS: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/healthz"),
        ("GET", "/healthz/db"),
        ("GET", "/openapi.json"),
        ("GET", "/docs"),
        ("GET", "/docs/oauth2-redirect"),
        ("GET", "/redoc"),
    }
)


@dataclass(frozen=True)
class SitePrincipal:
    actor_id: uuid.UUID
    roles: frozenset[str]
    org_id: uuid.UUID
    site_id: uuid.UUID
    ip: str
    settings: Settings

    def has(self, action: str) -> bool:
        return bool(PERMISSIONS[action].roles & self.roles)


def permissions_for(role: str) -> frozenset[str]:
    return frozenset(name for name, action in PERMISSIONS.items() if role in action.roles)


def get_current_principal(request: Request) -> SitePrincipal:
    """Resolve the caller through the IAM seam.

    In ``stub`` mode (the default, and what the tests use) the identity comes
    from ``X-Actor-Id`` / ``X-Actor-Roles``; replacing ``iam.resolve_principal``
    with the S2-IAM client is the documented integration point.
    """
    settings = Settings.from_env()
    return resolve_principal(request, settings)


def require_site_permission(action: str):
    """FastAPI dependency factory: 403 unless the caller holds ``action``."""
    if action not in PERMISSIONS:
        raise LookupError(f"unknown permission point configured: {action}")

    def dependency(principal: SitePrincipal = Depends(get_current_principal)) -> SitePrincipal:
        if not principal.has(action):
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "permission_denied",
                    "action": action,
                    "required_roles": sorted(PERMISSIONS[action].roles),
                    "actor_roles": sorted(principal.roles),
                },
            )
        return principal

    # Route-table introspection hook (tests/test_permission_matrix.py asserts
    # every route is wired to the action it declares).
    dependency.required_action = action  # type: ignore[attr-defined]
    return dependency
