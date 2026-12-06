"""Site-admin endpoints and the audit read API.

Only ``site_admin`` reaches anything in this module; the permission dependency
sits on every route individually (not on the router) so the route table diff in
``tests/test_permission_matrix.py`` can see each guard.
"""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import (
    SiteApplication,
    SiteAuditLog,
    SiteLead,
    SitePrivacyPolicy,
    SiteVisitSlot,
)
from ..permissions import SitePrincipal, require_site_permission
from ..schemas import (
    ApplicationDeleteRequest,
    ApplicationOut,
    AuditLogOut,
    LeadOut,
    PrivacyPolicyOut,
    PrivacyPolicyPublish,
    VisitSlotOut,
    VisitSlotUpdate,
)

router = APIRouter(prefix="/api/v1/site", tags=["site-admin"])


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _not_found(resource: str, resource_id: object) -> HTTPException:
    return HTTPException(
        status_code=404, detail={"code": "not_found", "resource": resource, "id": str(resource_id)}
    )


def _conflict(code: str, message: str, **extra: object) -> HTTPException:
    detail = {"code": code, "message": message}
    detail.update(extra)
    return HTTPException(status_code=409, detail=detail)


def _audit(
    db: Session,
    principal: SitePrincipal,
    *,
    action: str,
    target_type: str,
    target_id: uuid.UUID,
    before: dict | None,
    after: dict | None,
    detail: dict | None = None,
) -> None:
    audit.record_audit(
        db,
        actor_id=principal.actor_id,
        org_id=principal.org_id,
        site_id=principal.site_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        before=before,
        after=after,
        ip=principal.ip,
        salt=principal.settings.ip_hash_salt,
        detail=detail,
    )


@router.put("/visit-slots/{slot_id}", response_model=VisitSlotOut)
def configure_visit_slot(
    slot_id: uuid.UUID,
    payload: VisitSlotUpdate,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.visit_slot.configure")),
) -> VisitSlotOut:
    slot = db.get(SiteVisitSlot, slot_id, with_for_update=True)
    if slot is None or slot.org_id != principal.org_id or slot.site_id != principal.site_id:
        raise _not_found("site_visit_slot", slot_id)

    before = audit.snapshot(slot, audit.SLOT_FIELDS)
    if payload.label is not None:
        slot.label = payload.label
    if payload.starts_at is not None:
        slot.starts_at = payload.starts_at
    if payload.ends_at is not None:
        slot.ends_at = payload.ends_at
    if payload.capacity is not None:
        slot.capacity = payload.capacity
    if payload.is_open is not None:
        slot.is_open = payload.is_open
    if slot.ends_at <= slot.starts_at:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_slot_window", "message": "ends_at must be after starts_at"},
        )

    db.flush()
    _audit(
        db,
        principal,
        action="site.visit_slot.configure",
        target_type="site_visit_slot",
        target_id=slot.id,
        before=before,
        after=audit.snapshot(slot, audit.SLOT_FIELDS),
    )
    return VisitSlotOut.model_validate(slot)


@router.post("/leads/{lead_id}/retry", response_model=LeadOut)
def retry_lead_sync(
    lead_id: uuid.UUID,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.lead.retry")),
) -> LeadOut:
    lead = db.get(SiteLead, lead_id, with_for_update=True)
    if lead is None or lead.org_id != principal.org_id or lead.site_id != principal.site_id:
        raise _not_found("site_lead", lead_id)
    if lead.sync_status == "synced":
        raise _conflict("already_synced", "this lead is already synced", lead_id=str(lead.id))

    before = audit.snapshot(lead, audit.LEAD_FIELDS)
    lead.sync_status = "pending"
    lead.retry_count += 1
    lead.last_attempt_at = _now()
    lead.last_error = None
    db.flush()
    _audit(
        db,
        principal,
        action="site.lead.retry",
        target_type="site_lead",
        target_id=lead.id,
        before=before,
        after=audit.snapshot(lead, audit.LEAD_FIELDS),
        detail={"retry_count": lead.retry_count},
    )
    return LeadOut.model_validate(lead)


@router.post("/applications/{application_id}/delete", response_model=ApplicationOut)
def delete_application(
    application_id: uuid.UUID,
    payload: ApplicationDeleteRequest | None = None,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.application.delete")),
) -> ApplicationOut:
    application = db.get(SiteApplication, application_id, with_for_update=True)
    if (
        application is None
        or application.org_id != principal.org_id
        or application.site_id != principal.site_id
    ):
        raise _not_found("site_application", application_id)
    if application.deleted_at is not None:
        raise _conflict("already_deleted", "this application is already deleted")

    before = audit.snapshot(application, audit.APPLICATION_FIELDS)
    application.status = "deleted"
    application.deleted_at = _now()
    application.note = (payload.note if payload else None) or application.note
    db.flush()
    _audit(
        db,
        principal,
        action="site.application.delete",
        target_type="site_application",
        target_id=application.id,
        before=before,
        after=audit.snapshot(application, audit.APPLICATION_FIELDS),
        detail={"note": application.note},
    )
    return ApplicationOut.model_validate(application)


@router.post("/privacy-policies", status_code=201, response_model=PrivacyPolicyOut)
def publish_privacy_policy(
    payload: PrivacyPolicyPublish,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.privacy_policy.publish")),
) -> PrivacyPolicyOut:
    existing = db.scalar(
        select(SitePrivacyPolicy).where(
            SitePrivacyPolicy.org_id == principal.org_id,
            SitePrivacyPolicy.site_id == principal.site_id,
            SitePrivacyPolicy.version == payload.version,
        )
    )
    if existing is not None:
        raise _conflict("policy_version_exists", "this policy version already exists",
                        version=payload.version)

    previous = db.scalars(
        select(SitePrivacyPolicy).where(
            SitePrivacyPolicy.org_id == principal.org_id,
            SitePrivacyPolicy.site_id == principal.site_id,
            SitePrivacyPolicy.is_current.is_(True),
        )
    ).all()
    before_versions = [row.version for row in previous]
    for row in previous:
        row.is_current = False

    policy = SitePrivacyPolicy(
        org_id=principal.org_id,
        site_id=principal.site_id,
        version=payload.version,
        content_md=payload.content_md,
        effective_at=payload.effective_at,
        is_current=True,
        created_by=principal.actor_id,
    )
    db.add(policy)
    db.flush()
    _audit(
        db,
        principal,
        action="site.privacy_policy.publish",
        target_type="site_privacy_policy",
        target_id=policy.id,
        before={"current_versions": before_versions} if before_versions else None,
        after=audit.snapshot(policy, audit.POLICY_FIELDS),
        detail={"version": policy.version},
    )
    return PrivacyPolicyOut.model_validate(policy)


@router.get("/audit-logs", response_model=list[AuditLogOut])
def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    action: str | None = Query(default=None, max_length=80),
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.audit.read")),
) -> list[AuditLogOut]:
    stmt = select(SiteAuditLog).where(SiteAuditLog.org_id == principal.org_id)
    if action is not None:
        stmt = stmt.where(SiteAuditLog.action == action)
    rows = db.scalars(
        stmt.order_by(SiteAuditLog.created_at.desc(), SiteAuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [AuditLogOut.model_validate(row) for row in rows]
