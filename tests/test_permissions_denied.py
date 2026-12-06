"""Acceptance 1 — ``site_editor`` calling approve returns 403.

Also pins the rest of the deny matrix so "editor can approve" cannot reappear
through a refactor: the permission dependency runs *before* any read or write,
so a denied call leaves the audit table and the page state untouched.
"""

from __future__ import annotations

import uuid

import pytest

from helpers import (
    EDITOR,
    ORG_ID,
    SECOND_REVIEWER,
    SITE_ID,
    actor_headers,
    admin_headers,
    approve,
    audit_count,
    create_page,
    editor_headers,
    reviewer_headers,
    seed_application,
    seed_lead,
    seed_visit_slot,
    submit_review,
)


def test_editor_calling_approve_returns_403(client, owner_engine) -> None:
    page = create_page(client)
    submit_review(client, page["id"])
    baseline = audit_count(owner_engine)

    response = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/approve",
        json={"note": "自批"},
        headers=editor_headers(),
    )

    assert response.status_code == 403, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "permission_denied"
    assert detail["action"] == "site.page.approve"
    assert "site_admin" in detail["required_roles"]
    assert detail["actor_roles"] == ["site_editor"]
    # The refusal wrote nothing: no audit row, page still in review.
    assert audit_count(owner_engine) == baseline
    viewed = client.get(f"/api/v1/site/pages/{page['id']}", headers=editor_headers())
    assert viewed.json()["status"] == "in_review"
    assert viewed.json()["versions"][0]["status"] == "submitted"


def test_editor_calling_publish_and_rollback_returns_403(client) -> None:
    page = create_page(client)
    submit_review(client, page["id"])
    approve(client, page["id"])

    publish = client.post(
        f"/api/v1/site/pages/{page['id']}/publish", json={}, headers=editor_headers()
    )
    rollback = client.post(
        f"/api/v1/site/pages/{page['id']}/rollback",
        json={"version_no": 1},
        headers=editor_headers(),
    )
    assert publish.status_code == 403, publish.text
    assert publish.json()["detail"]["action"] == "site.page.publish"
    assert rollback.status_code == 403, rollback.text
    assert rollback.json()["detail"]["action"] == "site.page.rollback"


def test_reviewer_cannot_create_edit_or_submit(client) -> None:
    created = client.post(
        "/api/v1/site/pages",
        json={"slug": "reviewer-draft", "title": "越权草稿"},
        headers=reviewer_headers(),
    )
    assert created.status_code == 403, created.text
    assert created.json()["detail"]["action"] == "site.page.create"

    page = create_page(client)
    edited = client.patch(
        f"/api/v1/site/pages/{page['id']}",
        json={"title": "审核员改稿"},
        headers=reviewer_headers(),
    )
    assert edited.status_code == 403, edited.text
    submitted = client.post(
        f"/api/v1/site/pages/{page['id']}/submit-review", headers=reviewer_headers()
    )
    assert submitted.status_code == 403, submitted.text
    media = client.post(
        "/api/v1/site/media",
        json={"filename": "cover.png", "content_type": "image/png", "size_bytes": 1024},
        headers=reviewer_headers(),
    )
    assert media.status_code == 403, media.text
    assert media.json()["detail"]["action"] == "site.media.upload"


@pytest.mark.parametrize(
    ("method", "path", "payload", "action"),
    [
        ("PUT", "/api/v1/site/visit-slots/{slot}", {"capacity": 30}, "site.visit_slot.configure"),
        ("POST", "/api/v1/site/leads/{lead}/retry", None, "site.lead.retry"),
        (
            "POST",
            "/api/v1/site/applications/{application}/delete",
            {"note": "越权删除"},
            "site.application.delete",
        ),
        (
            "POST",
            "/api/v1/site/privacy-policies",
            {"version": "v2", "content_md": "正文", "effective_at": "2026-12-10T00:00:00+08:00"},
            "site.privacy_policy.publish",
        ),
        ("GET", "/api/v1/site/audit-logs", None, "site.audit.read"),
    ],
)
def test_editor_and_reviewer_cannot_reach_admin_endpoints(
    client, owner_session, method: str, path: str, payload, action: str
) -> None:
    slot = seed_visit_slot(owner_session)
    lead = seed_lead(owner_session)
    application = seed_application(owner_session)
    url = path.format(slot=slot, lead=lead, application=application)

    for headers in (editor_headers(), reviewer_headers()):
        response = client.request(method, url, json=payload, headers=headers)
        assert response.status_code == 403, response.text
        assert response.json()["detail"]["action"] == action


def test_missing_identity_is_401(client) -> None:
    response = client.post("/api/v1/site/pages", json={"slug": "x-1", "title": "无身份"})
    assert response.status_code == 401, response.text
    assert response.json()["detail"]["code"] == "authentication_required"


def test_missing_role_is_403(client) -> None:
    headers = {"X-Actor-Id": str(EDITOR), "X-Org-Id": str(ORG_ID), "X-Site-Id": str(SITE_ID)}
    response = client.post("/api/v1/site/pages", json={"slug": "x-2", "title": "无角色"}, headers=headers)
    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == "role_required"


def test_unknown_role_is_403(client) -> None:
    headers = actor_headers(EDITOR, ("site_root",))
    response = client.post("/api/v1/site/pages", json={"slug": "x-3", "title": "未知角色"}, headers=headers)
    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == "unknown_role"


def test_permissions_are_additive_for_multi_role_principals(client) -> None:
    # A person holding both editor and reviewer may submit and then approve a
    # different person's version.
    dual = actor_headers(EDITOR, ("site_editor", "site_reviewer"))
    page = create_page(client, headers=dual)
    submit_review(client, page["id"], headers=dual)
    approved = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/approve",
        json={"note": "换人审核"},
        headers=reviewer_headers(),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"


def test_page_of_another_org_is_not_visible(client) -> None:
    page = create_page(client)
    other = actor_headers(SECOND_REVIEWER, ("site_reviewer",), org_id=uuid.UUID(int=7))
    response = client.get(f"/api/v1/site/pages/{page['id']}", headers=other)
    assert response.status_code == 404, response.text


def test_admin_holds_editor_and_reviewer_actions(client) -> None:
    page = create_page(client, headers=admin_headers())
    submit_review(client, page["id"], headers=admin_headers())
    approved = approve(client, page["id"], headers=admin_headers(actor=SECOND_REVIEWER))
    published = client.post(
        f"/api/v1/site/pages/{page['id']}/publish", json={}, headers=admin_headers()
    )
    assert approved["status"] == "approved"
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"


def test_editor_cannot_read_audit_log(client) -> None:
    response = client.get("/api/v1/site/audit-logs", headers=editor_headers())
    assert response.status_code == 403, response.text
    assert response.json()["detail"]["action"] == "site.audit.read"


def test_unknown_action_in_dependency_factory_is_a_bug() -> None:
    from app.permissions import require_site_permission

    with pytest.raises(LookupError):
        require_site_permission("site.page.teleport")


def test_admin_action_on_unknown_actor_still_401(client) -> None:
    headers = {"X-Actor-Roles": "site_admin"}
    response = client.post("/api/v1/site/pages", json={"slug": "x-4", "title": "缺 actor"}, headers=headers)
    assert response.status_code == 401, response.text
