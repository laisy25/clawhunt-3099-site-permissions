"""Acceptance 2 — the submitter cannot review their own version.

``site_admin`` is not exempt from the rule; the escape hatch for a one-person
content team is the ``SITE_ALLOW_SELF_REVIEW=true`` environment variable, and
when it is on the audit row is flagged ``self_review=true`` so the exception is
visible later.
"""

from __future__ import annotations

import pytest

from helpers import (
    ADMIN,
    EDITOR,
    REVIEWER,
    admin_headers,
    audit_count,
    audit_of,
    create_page,
    editor_headers,
    reviewer_headers,
    submit_review,
)


def test_admin_cannot_approve_own_submitted_version(client, owner_engine) -> None:
    page = create_page(client, headers=admin_headers())
    submit_review(client, page["id"], headers=admin_headers())
    baseline = audit_count(owner_engine)

    response = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/approve",
        json={"note": "自己批自己"},
        headers=admin_headers(),
    )

    assert response.status_code == 403, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "self_review_forbidden"
    assert detail["page_id"] == page["id"]
    assert detail["version_no"] == 1
    assert audit_count(owner_engine) == baseline
    viewed = client.get(f"/api/v1/site/pages/{page['id']}", headers=admin_headers()).json()
    assert viewed["status"] == "in_review"
    assert viewed["versions"][0]["status"] == "submitted"


def test_default_is_deny_when_env_var_is_absent(client, monkeypatch) -> None:
    monkeypatch.delenv("SITE_ALLOW_SELF_REVIEW", raising=False)
    page = create_page(client, headers=admin_headers())
    submit_review(client, page["id"], headers=admin_headers())
    response = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/approve", json={}, headers=admin_headers()
    )
    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == "self_review_forbidden"


def test_admin_cannot_reject_own_submitted_version(client) -> None:
    page = create_page(client, headers=admin_headers())
    submit_review(client, page["id"], headers=admin_headers())
    response = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/reject",
        json={"note": "自我驳回"},
        headers=admin_headers(),
    )
    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == "self_review_forbidden"


def test_editor_with_reviewer_role_still_cannot_review_own_version(client) -> None:
    dual = admin_headers(actor=EDITOR)
    dual["X-Actor-Roles"] = "site_editor,site_reviewer"
    page = create_page(client, headers=dual)
    submit_review(client, page["id"], headers=dual)
    response = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/approve", json={}, headers=dual
    )
    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == "self_review_forbidden"


def test_other_reviewer_approves_and_is_not_flagged(client, owner_engine) -> None:
    page = create_page(client)
    submit_review(client, page["id"])
    approved = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/approve",
        json={"note": "复审通过"},
        headers=reviewer_headers(),
    )
    assert approved.status_code == 200, approved.text
    rows = audit_of(owner_engine, "site.page.approve")
    assert len(rows) == 1
    assert rows[0]["self_review"] is False
    assert rows[0]["actor_id"] == REVIEWER


def test_env_flag_allows_self_review_and_marks_the_audit_row(
    client, owner_engine, monkeypatch
) -> None:
    monkeypatch.setenv("SITE_ALLOW_SELF_REVIEW", "true")
    page = create_page(client, headers=admin_headers())
    submit_review(client, page["id"], headers=admin_headers())

    approved = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/approve",
        json={"note": "单内容人员场景"},
        headers=admin_headers(),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"

    rows = audit_of(owner_engine, "site.page.approve")
    assert len(rows) == 1
    assert rows[0]["self_review"] is True
    assert rows[0]["actor_id"] == ADMIN
    assert rows[0]["detail"]["version_no"] == 1


def test_env_flag_also_applies_to_reject_and_marks_it(client, owner_engine, monkeypatch) -> None:
    monkeypatch.setenv("SITE_ALLOW_SELF_REVIEW", "1")
    page = create_page(client, headers=admin_headers())
    submit_review(client, page["id"], headers=admin_headers())
    rejected = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/reject",
        json={"note": "自查发现错别字"},
        headers=admin_headers(),
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    rows = audit_of(owner_engine, "site.page.reject")
    assert rows[0]["self_review"] is True


@pytest.mark.parametrize("flag", ["false", "0", "off", ""])
def test_flag_values_that_mean_deny(client, monkeypatch, flag: str) -> None:
    monkeypatch.setenv("SITE_ALLOW_SELF_REVIEW", flag)
    page = create_page(client, headers=admin_headers())
    submit_review(client, page["id"], headers=admin_headers())
    response = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/approve", json={}, headers=admin_headers()
    )
    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == "self_review_forbidden"


def test_self_review_flag_does_not_leak_into_other_people_actions(
    client, owner_engine, monkeypatch
) -> None:
    # Same person submits their page, a colleague reviews it: the reviewer's
    # audit row must stay unflagged.
    monkeypatch.setenv("SITE_ALLOW_SELF_REVIEW", "true")
    page = create_page(client, headers=admin_headers())
    submit_review(client, page["id"], headers=admin_headers())
    approved = client.post(
        f"/api/v1/site/pages/{page['id']}/versions/1/approve",
        json={},
        headers=editor_headers(actor=EDITOR)
        | {"X-Actor-Roles": "site_reviewer"},
    )
    assert approved.status_code == 200, approved.text
    assert audit_of(owner_engine, "site.page.approve")[0]["self_review"] is False
