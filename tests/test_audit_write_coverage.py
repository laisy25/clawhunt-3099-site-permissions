"""Acceptance 3 — every back-office write endpoint appends exactly one audit row.

The scenario table below is the endpoint inventory: each entry prepares any
prerequisite state (through the API, as a real user would) and returns the one
audited call under test.  The row count is sampled immediately before that call,
so setup writes are excluded.  A route added without a scenario fails
``test_scenario_inventory_covers_every_write_route``.
"""

from __future__ import annotations

import hashlib
import uuid

import pytest

from helpers import (
    ADMIN,
    EDITOR,
    ORG_ID,
    REVIEWER,
    SITE_ID,
    admin_headers,
    approve,
    audit_rows,
    create_page,
    create_version,
    editor_headers,
    publish,
    reviewer_headers,
    seed_application,
    seed_lead,
    seed_visit_slot,
    submit_review,
    walk_routes,
)

HEX64 = 64


def _create_page(client, session):
    return lambda: client.post(
        "/api/v1/site/pages",
        json={"slug": "scenario-page", "title": "场景页面", "body_md": "# 场景正文"},
        headers=editor_headers(),
    )


def _edit_page(client, session):
    page = create_page(client)
    return lambda: client.patch(
        f"/api/v1/site/pages/{page['id']}",
        json={"title": "修订后的标题", "body_md": "# 修订正文"},
        headers=editor_headers(),
    )


def _create_version(client, session):
    page = create_page(client)
    submit_review(client, page["id"])
    approve(client, page["id"])
    publish(client, page["id"])
    return lambda: client.post(
        f"/api/v1/site/pages/{page['id']}/versions", headers=editor_headers()
    )


def _upload_media(client, session):
    return lambda: client.post(
        "/api/v1/site/media",
        json={
            "filename": "membership-cover.png",
            "content_type": "image/png",
            "size_bytes": 40960,
            "storage_key": "site/media/demo-cover.png",
        },
        headers=editor_headers(),
    )


def _submit_review(client, session):
    page = create_page(client)
    return lambda: client.post(
        f"/api/v1/site/pages/{page['id']}/submit-review", headers=editor_headers()
    )


def _approve(client, session):
    page = create_page(client)
    submit_review(client, page["id"])
    return lambda: client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/approve",
        json={"note": "通过"},
        headers=reviewer_headers(),
    )


def _reject(client, session):
    page = create_page(client)
    submit_review(client, page["id"])
    return lambda: client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/reject",
        json={"note": "补联系方式"},
        headers=reviewer_headers(),
    )


def _publish(client, session):
    page = create_page(client)
    submit_review(client, page["id"])
    approve(client, page["id"])
    return lambda: client.post(
        f"/api/v1/site/pages/{page['id']}/publish", json={}, headers=reviewer_headers()
    )


def _rollback(client, session):
    page = create_page(client)
    submit_review(client, page["id"])
    approve(client, page["id"])
    publish(client, page["id"], 1)
    create_version(client, page["id"])
    submit_review(client, page["id"])
    approve(client, page["id"], 2)
    publish(client, page["id"], 2)
    return lambda: client.post(
        f"/api/v1/site/pages/{page['id']}/rollback",
        json={"version_no": 1, "note": "线上文案回滚"},
        headers=reviewer_headers(),
    )


def _configure_visit_slot(client, session):
    slot = seed_visit_slot(session)
    return lambda: client.put(
        f"/api/v1/site/visit-slots/{slot}",
        json={"capacity": 35, "label": "周四上午参观"},
        headers=admin_headers(),
    )


def _retry_lead(client, session):
    lead = seed_lead(session)
    return lambda: client.post(f"/api/v1/site/leads/{lead}/retry", headers=admin_headers())


def _delete_application(client, session):
    application = seed_application(session)
    return lambda: client.post(
        f"/api/v1/site/applications/{application}/delete",
        json={"note": "重复报名已合并"},
        headers=admin_headers(),
    )


def _publish_privacy_policy(client, session):
    return lambda: client.post(
        "/api/v1/site/privacy-policies",
        json={
            "version": "2026.12",
            "content_md": "# 隐私政策\n\n虚构的示例条款。",
            "effective_at": "2026-12-15T00:00:00+08:00",
        },
        headers=admin_headers(),
    )


SCENARIOS = {
    "create_page": (
        _create_page,
        {"status": 201, "action": "site.page.create", "target_type": "site_page",
         "before": False, "after": True, "actor": EDITOR},
    ),
    "edit_page": (
        _edit_page,
        {"status": 200, "action": "site.page.edit", "target_type": "site_page",
         "before": True, "after": True, "actor": EDITOR},
    ),
    "create_version": (
        _create_version,
        {"status": 201, "action": "site.page.create_version", "target_type": "site_page",
         "before": True, "after": True, "actor": EDITOR},
    ),
    "upload_media": (
        _upload_media,
        {"status": 201, "action": "site.media.upload", "target_type": "site_media",
         "before": False, "after": True, "actor": EDITOR},
    ),
    "submit_review": (
        _submit_review,
        {"status": 200, "action": "site.page.submit_review", "target_type": "site_page_version",
         "before": True, "after": True, "actor": EDITOR},
    ),
    "approve": (
        _approve,
        {"status": 200, "action": "site.page.approve", "target_type": "site_page_version",
         "before": True, "after": True, "actor": REVIEWER},
    ),
    "reject": (
        _reject,
        {"status": 200, "action": "site.page.reject", "target_type": "site_page_version",
         "before": True, "after": True, "actor": REVIEWER},
    ),
    "publish": (
        _publish,
        {"status": 200, "action": "site.page.publish", "target_type": "site_page_version",
         "before": True, "after": True, "actor": REVIEWER},
    ),
    "rollback": (
        _rollback,
        {"status": 200, "action": "site.page.rollback", "target_type": "site_page_version",
         "before": True, "after": True, "actor": REVIEWER},
    ),
    "configure_visit_slot": (
        _configure_visit_slot,
        {"status": 200, "action": "site.visit_slot.configure", "target_type": "site_visit_slot",
         "before": True, "after": True, "actor": ADMIN},
    ),
    "retry_lead": (
        _retry_lead,
        {"status": 200, "action": "site.lead.retry", "target_type": "site_lead",
         "before": True, "after": True, "actor": ADMIN},
    ),
    "delete_application": (
        _delete_application,
        {"status": 200, "action": "site.application.delete", "target_type": "site_application",
         "before": True, "after": True, "actor": ADMIN},
    ),
    "publish_privacy_policy": (
        _publish_privacy_policy,
        {"status": 201, "action": "site.privacy_policy.publish",
         "target_type": "site_privacy_policy", "before": False, "after": True, "actor": ADMIN},
    ),
}


def _hex(value: str) -> bool:
    return isinstance(value, str) and len(value) == HEX64 and all(
        c in "0123456789abcdef" for c in value.lower()
    )


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_write_endpoint_appends_exactly_one_audit_row(
    client, owner_engine, owner_session, name: str
) -> None:
    prepare, expected = SCENARIOS[name]
    call = prepare(client, owner_session)
    baseline = {row["id"] for row in audit_rows(owner_engine)}

    response = call()

    assert response.status_code == expected["status"], response.text
    rows = audit_rows(owner_engine)
    inserted = [row for row in rows if row["id"] not in baseline]
    assert len(inserted) == 1, f"{name}: expected 1 audit row, got {len(inserted)}"

    row = inserted[0]
    assert row["action"] == expected["action"]
    assert row["target_type"] == expected["target_type"]
    assert row["actor_id"] == expected["actor"]
    assert row["org_id"] == ORG_ID
    assert row["site_id"] == SITE_ID
    assert isinstance(row["target_id"], uuid.UUID)
    assert _hex(row["ip_hash"]), f"ip_hash is not a sha256 hex digest: {row['ip_hash']!r}"
    assert (row["before_hash"] is not None) is expected["before"]
    assert (row["after_hash"] is not None) is expected["after"]
    if expected["before"]:
        assert _hex(row["before_hash"])
    if expected["after"]:
        assert _hex(row["after_hash"])
    assert row["self_review"] is False
    assert row["created_at"] is not None


def test_scenario_inventory_covers_every_write_route() -> None:
    from app.main import create_app
    from app.permissions import ENDPOINT_ACTIONS

    app = create_app()
    write_routes = set()
    for route in walk_routes(app.routes):
        if not hasattr(route, "methods") or not hasattr(route, "path"):
            continue
        for method in set(route.methods) - {"HEAD", "OPTIONS"}:
            if method == "GET":
                continue
            if (method, route.path) in ENDPOINT_ACTIONS:
                write_routes.add((method, route.path))
    assert len(write_routes) == len(SCENARIOS), (
        f"{len(write_routes)} write routes but {len(SCENARIOS)} audit scenarios"
    )
    declared_actions = [expected["action"] for _, expected in SCENARIOS.values()]
    assert len(declared_actions) == len(set(declared_actions)), "two scenarios share an action"
    assert all(action.startswith("site.") for action in declared_actions)


def test_two_consecutive_writes_append_two_rows(client, owner_engine) -> None:
    page = create_page(client)
    submit_review(client, page["id"])
    rows = audit_rows(owner_engine)
    actions = [row["action"] for row in rows]
    assert actions == ["site.page.create", "site.page.submit_review"]
    assert len({row["id"] for row in rows}) == 2


def test_denied_write_does_not_append_a_row(client, owner_engine) -> None:
    page = create_page(client)
    submit_review(client, page["id"])
    baseline = len(audit_rows(owner_engine))
    denied = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/approve", json={}, headers=editor_headers()
    )
    assert denied.status_code == 403
    assert len(audit_rows(owner_engine)) == baseline


def test_illegal_transition_does_not_append_a_row(client, owner_engine) -> None:
    page = create_page(client)
    baseline = len(audit_rows(owner_engine))
    illegal = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/approve", json={}, headers=reviewer_headers()
    )
    assert illegal.status_code == 409
    assert illegal.json()["detail"]["code"] == "version_not_in_review"
    assert len(audit_rows(owner_engine)) == baseline


def test_ip_is_not_stored_in_clear(client, owner_engine) -> None:
    client.post(
        "/api/v1/site/pages",
        json={"slug": "ip-check", "title": "IP 检查"},
        headers=editor_headers(ip="198.51.100.23"),
    )
    row = audit_rows(owner_engine)[0]
    assert "198.51.100.23" not in str(row)
    assert row["ip_hash"] == hashlib.sha256(b"unit-test-salt-3099:198.51.100.23").hexdigest()
