"""Shared fixtures for the test suite: identities, API flows, direct seeding."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, Iterable

from sqlalchemy import text

ORG_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
SITE_ID = uuid.UUID("22222222-2222-4222-8222-222222222222")
OTHER_ORG_ID = uuid.UUID("33333333-3333-4333-8333-333333333333")

EDITOR = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000001")
REVIEWER = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000002")
ADMIN = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000003")
SECOND_REVIEWER = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000004")


def actor_headers(
    actor: uuid.UUID,
    roles: Iterable[str],
    *,
    org_id: uuid.UUID = ORG_ID,
    site_id: uuid.UUID = SITE_ID,
    ip: str = "203.0.113.10",
) -> dict[str, str]:
    return {
        "X-Actor-Id": str(actor),
        "X-Actor-Roles": ",".join(roles),
        "X-Org-Id": str(org_id),
        "X-Site-Id": str(site_id),
        "X-Forwarded-For": ip,
    }


def editor_headers(**kwargs: Any) -> dict[str, str]:
    return actor_headers(kwargs.pop("actor", EDITOR), ("site_editor",), **kwargs)


def reviewer_headers(**kwargs: Any) -> dict[str, str]:
    return actor_headers(kwargs.pop("actor", REVIEWER), ("site_reviewer",), **kwargs)


def admin_headers(**kwargs: Any) -> dict[str, str]:
    return actor_headers(kwargs.pop("actor", ADMIN), ("site_admin",), **kwargs)


def create_page(
    client,
    *,
    slug: str = "about-membership",
    title: str = "会员权益说明",
    body: str = "# 会员权益\n\n虚构的示例正文。",
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    response = client.post(
        "/api/v1/site/pages",
        json={"slug": slug, "title": title, "body_md": body},
        headers=headers or editor_headers(),
    )
    assert response.status_code == 201, response.text
    return response.json()


def submit_review(client, page_id: str, *, headers: dict[str, str] | None = None) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/site/pages/{page_id}/submit-review",
        headers=headers or editor_headers(),
    )
    assert response.status_code == 200, response.text
    return response.json()


def approve(
    client,
    page_id: str,
    version_no: int = 1,
    *,
    headers: dict[str, str] | None = None,
    note: str | None = "内容符合规范",
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/site/pages/{page_id}/versions/{version_no}/approve",
        json={"note": note},
        headers=headers or reviewer_headers(),
    )
    assert response.status_code == 200, response.text
    return response.json()


def reject(
    client,
    page_id: str,
    version_no: int = 1,
    *,
    headers: dict[str, str] | None = None,
    note: str | None = "缺少联系方式说明",
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/site/pages/{page_id}/versions/{version_no}/reject",
        json={"note": note},
        headers=headers or reviewer_headers(),
    )
    assert response.status_code == 200, response.text
    return response.json()


def publish(
    client,
    page_id: str,
    version_no: int | None = None,
    *,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/site/pages/{page_id}/publish",
        json={"version_no": version_no},
        headers=headers or reviewer_headers(),
    )
    assert response.status_code == 200, response.text
    return response.json()


def create_version(
    client, page_id: str, *, headers: dict[str, str] | None = None
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/site/pages/{page_id}/versions",
        headers=headers or editor_headers(),
    )
    assert response.status_code == 201, response.text
    return response.json()


def seed_visit_slot(
    session,
    *,
    label: str = "周三下午参观",
    capacity: int = 20,
    is_open: bool = True,
) -> uuid.UUID:
    from app.models import SiteVisitSlot

    now = dt.datetime.now(dt.timezone.utc)
    slot = SiteVisitSlot(
        org_id=ORG_ID,
        site_id=SITE_ID,
        label=label,
        starts_at=now + dt.timedelta(days=7),
        ends_at=now + dt.timedelta(days=7, hours=2),
        capacity=capacity,
        is_open=is_open,
    )
    session.add(slot)
    session.commit()
    return slot.id


def seed_lead(session, *, sync_status: str = "failed", company: str = "示例会员企业甲") -> uuid.UUID:
    from app.models import SiteLead

    lead = SiteLead(
        org_id=ORG_ID,
        site_id=SITE_ID,
        name="示例联系人",
        company=company,
        contact_hash="0" * 64,
        sync_status=sync_status,
        retry_count=1,
        last_error="crm timeout",
    )
    session.add(lead)
    session.commit()
    return lead.id


def seed_application(session, *, status: str = "active") -> uuid.UUID:
    from app.models import SiteApplication

    application = SiteApplication(
        org_id=ORG_ID,
        site_id=SITE_ID,
        applicant_name="示例申请人",
        applicant_email_hash="1" * 64,
        status=status,
    )
    session.add(application)
    session.commit()
    return application.id


def audit_rows(engine) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, org_id, site_id, actor_id, action, target_type, target_id,"
                " before_hash, after_hash, ip_hash, self_review, detail, created_at"
                " FROM site_audit_log ORDER BY created_at, id"
            )
        ).mappings()
        return [dict(row) for row in rows]


def audit_count(engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM site_audit_log")).scalar_one())


def audit_of(engine, action: str) -> list[dict[str, Any]]:
    return [row for row in audit_rows(engine) if row["action"] == action]


def walk_routes(routes) -> list:
    """FastAPI keeps included routers lazy; walk ``original_router`` to see them."""
    found: list = []
    for route in routes:
        included = getattr(route, "original_router", None)
        if included is not None:
            found.extend(walk_routes(included.routes))
        else:
            found.append(route)
    return found
