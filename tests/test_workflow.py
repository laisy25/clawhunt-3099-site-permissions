"""End-to-end workflow: draft → review → publish → rollback, and the guard
rails around it (state machine, tenant isolation, audit read API)."""

from __future__ import annotations

import uuid

from helpers import (
    ADMIN,
    EDITOR,
    REVIEWER,
    admin_headers,
    approve,
    audit_rows,
    create_page,
    create_version,
    editor_headers,
    publish,
    reject,
    reviewer_headers,
    seed_application,
    seed_lead,
    seed_visit_slot,
    submit_review,
)


def test_full_lifecycle_and_audit_order(client, owner_engine) -> None:
    page = create_page(client)
    edited = client.patch(
        f"/api/v1/site/pages/{page['id']}",
        json={"title": "会员权益说明（修订）", "body_md": "# 修订后的正文"},
        headers=editor_headers(),
    )
    assert edited.status_code == 200, edited.text
    submit_review(client, page["id"])
    approve(client, page["id"])
    published = client.post(
        f"/api/v1/site/pages/{page['id']}/publish", json={}, headers=reviewer_headers()
    )

    assert published.status_code == 200, published.text
    body = published.json()
    assert body["status"] == "published"
    assert body["published_version_no"] == 1
    assert body["versions"][0]["status"] == "published"

    actions = [row["action"] for row in audit_rows(owner_engine)]
    assert actions == [
        "site.page.create",
        "site.page.edit",
        "site.page.submit_review",
        "site.page.approve",
        "site.page.publish",
    ]


def test_publish_before_approval_is_409(client, owner_engine) -> None:
    page = create_page(client)
    submit_review(client, page["id"])
    response = client.post(
        f"/api/v1/site/pages/{page['id']}/publish", json={}, headers=reviewer_headers()
    )
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "version_not_approved"
    assert len(audit_rows(owner_engine)) == 2


def test_reject_then_edit_then_resubmit(client, owner_engine) -> None:
    page = create_page(client)
    submit_review(client, page["id"])
    rejected = reject(client, page["id"], note="缺少隐私政策链接")
    assert rejected["status"] == "rejected"
    assert rejected["versions"][0]["review_note"] == "缺少隐私政策链接"

    edited = client.patch(
        f"/api/v1/site/pages/{page['id']}",
        json={"body_md": "# 补充了隐私政策链接"},
        headers=editor_headers(),
    )
    assert edited.status_code == 200, edited.text
    submit_review(client, page["id"])
    approved = approve(client, page["id"])
    assert approved["status"] == "approved"

    actions = [row["action"] for row in audit_rows(owner_engine)]
    assert actions == [
        "site.page.create",
        "site.page.submit_review",
        "site.page.reject",
        "site.page.edit",
        "site.page.submit_review",
        "site.page.approve",
    ]


def test_edit_while_in_review_is_409(client) -> None:
    page = create_page(client)
    submit_review(client, page["id"])
    response = client.patch(
        f"/api/v1/site/pages/{page['id']}",
        json={"title": "审核中改稿"},
        headers=editor_headers(),
    )
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "page_not_editable"


def test_duplicate_slug_is_409(client) -> None:
    create_page(client, slug="membership-faq")
    duplicate = client.post(
        "/api/v1/site/pages",
        json={"slug": "membership-faq", "title": "重复 slug"},
        headers=editor_headers(),
    )
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["detail"]["code"] == "slug_exists"


def test_new_version_and_rollback_chain(client, owner_engine) -> None:
    page = create_page(client)
    submit_review(client, page["id"])
    approve(client, page["id"])
    publish(client, page["id"], 1)

    v2 = create_version(client, page["id"])
    assert v2["current_version_no"] == 2
    assert v2["status"] == "draft"
    submit_review(client, page["id"])
    approve(client, page["id"], 2)
    published_v2 = publish(client, page["id"], 2)
    assert published_v2["published_version_no"] == 2

    rollback = client.post(
        f"/api/v1/site/pages/{page['id']}/rollback",
        json={"version_no": 1, "note": "回滚到首版"},
        headers=reviewer_headers(),
    )
    assert rollback.status_code == 200, rollback.text
    body = rollback.json()
    assert body["published_version_no"] == 1
    full = client.get(f"/api/v1/site/pages/{page['id']}", headers=reviewer_headers()).json()
    statuses = {v["version_no"]: v["status"] for v in full["versions"]}
    assert statuses == {1: "published", 2: "superseded"}

    actions = [row["action"] for row in audit_rows(owner_engine)]
    assert actions.count("site.page.publish") == 2
    assert actions.count("site.page.rollback") == 1


def test_rollback_to_current_version_is_409(client) -> None:
    page = create_page(client)
    submit_review(client, page["id"])
    approve(client, page["id"])
    publish(client, page["id"], 1)
    response = client.post(
        f"/api/v1/site/pages/{page['id']}/rollback",
        json={"version_no": 1},
        headers=reviewer_headers(),
    )
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "already_published"


def test_rollback_to_unknown_version_is_404(client) -> None:
    page = create_page(client)
    response = client.post(
        f"/api/v1/site/pages/{page['id']}/rollback",
        json={"version_no": 9},
        headers=reviewer_headers(),
    )
    assert response.status_code == 404, response.text


def test_visit_slot_window_is_validated(client, owner_session) -> None:
    slot = seed_visit_slot(owner_session)
    response = client.put(
        f"/api/v1/site/visit-slots/{slot}",
        json={"starts_at": "2026-12-20T10:00:00+08:00", "ends_at": "2026-12-20T09:00:00+08:00"},
        headers=admin_headers(),
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "invalid_slot_window"


def test_lead_retry_twice_then_synced_is_409(client, owner_session) -> None:
    lead = seed_lead(owner_session)
    first = client.post(f"/api/v1/site/leads/{lead}/retry", headers=admin_headers())
    assert first.status_code == 200, first.text
    assert first.json()["retry_count"] == 2

    # Mark it synced out of band, then retry must be refused.
    from sqlalchemy import text

    owner_session.execute(
        text("UPDATE site_lead SET sync_status = 'synced' WHERE id = :id"), {"id": lead}
    )
    owner_session.commit()
    second = client.post(f"/api/v1/site/leads/{lead}/retry", headers=admin_headers())
    assert second.status_code == 409, second.text
    assert second.json()["detail"]["code"] == "already_synced"


def test_application_delete_twice_is_409(client, owner_session) -> None:
    application = seed_application(owner_session)
    first = client.post(
        f"/api/v1/site/applications/{application}/delete", json={}, headers=admin_headers()
    )
    assert first.status_code == 200, first.text
    assert first.json()["deleted_at"] is not None
    second = client.post(
        f"/api/v1/site/applications/{application}/delete", json={}, headers=admin_headers()
    )
    assert second.status_code == 409, second.text
    assert second.json()["detail"]["code"] == "already_deleted"


def test_privacy_policy_version_is_unique(client) -> None:
    payload = {
        "version": "2026.11",
        "content_md": "# 隐私政策\n\n示例条款。",
        "effective_at": "2026-12-01T00:00:00+08:00",
    }
    first = client.post("/api/v1/site/privacy-policies", json=payload, headers=admin_headers())
    assert first.status_code == 201, first.text
    duplicate = client.post("/api/v1/site/privacy-policies", json=payload, headers=admin_headers())
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["detail"]["code"] == "policy_version_exists"


def test_media_upload_requires_existing_page(client) -> None:
    response = client.post(
        "/api/v1/site/media",
        json={
            "filename": "missing.png",
            "content_type": "image/png",
            "size_bytes": 12,
            "page_id": str(uuid.uuid4()),
        },
        headers=editor_headers(),
    )
    assert response.status_code == 404, response.text


def test_audit_log_api_is_read_only_and_filterable(client, owner_engine) -> None:
    page = create_page(client)
    submit_review(client, page["id"])
    approve(client, page["id"])

    all_rows = client.get(
        "/api/v1/site/audit-logs", params={"limit": 2}, headers=admin_headers()
    )
    assert all_rows.status_code == 200, all_rows.text
    assert len(all_rows.json()) == 2

    filtered = client.get(
        "/api/v1/site/audit-logs",
        params={"action": "site.page.approve"},
        headers=admin_headers(),
    )
    assert filtered.status_code == 200, filtered.text
    rows = filtered.json()
    assert len(rows) == 1
    assert rows[0]["action"] == "site.page.approve"
    assert rows[0]["actor_id"] == str(REVIEWER)
    assert rows[0]["self_review"] is False
    assert rows[0]["before_hash"] is not None
    assert rows[0]["after_hash"] is not None

    for method in ("POST", "PUT", "PATCH", "DELETE"):
        response = client.request(method, "/api/v1/site/audit-logs", json={}, headers=admin_headers())
        assert response.status_code == 405, f"{method} must not exist on the audit API"


def test_health_endpoints(client) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}
    db_health = client.get("/healthz/db")
    assert db_health.status_code == 200
    assert db_health.json()["database"] == "reachable"


def test_audit_logs_are_scoped_per_org(client, owner_engine) -> None:
    create_page(client, slug="org-scope", title="租户隔离示例")
    other_admin = admin_headers(org_id=uuid.UUID(int=9))
    response = client.get("/api/v1/site/audit-logs", headers=other_admin)
    assert response.status_code == 200, response.text
    assert response.json() == []


def test_self_review_flag_is_stored_as_boolean(client, owner_engine, monkeypatch) -> None:
    monkeypatch.setenv("SITE_ALLOW_SELF_REVIEW", "true")
    page = create_page(client, headers=admin_headers())
    submit_review(client, page["id"], headers=admin_headers())
    approve(client, page["id"], headers=admin_headers())
    row = [r for r in audit_rows(owner_engine) if r["action"] == "site.page.approve"][0]
    assert row["self_review"] is True
    assert row["actor_id"] == ADMIN
