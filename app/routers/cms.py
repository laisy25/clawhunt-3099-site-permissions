"""Back-office CMS endpoints: drafts, media, review, publish, rollback.

Every write here follows the same shape:

1. ``require_site_permission(...)`` decides whether the caller may act at all
   (403 before anything is read or written);
2. the target row is locked (``SELECT ... FOR UPDATE``) and the state machine is
   validated (409 on an illegal transition);
3. the domain change and its ``site_audit_log`` row are written in one
   transaction, so the audit trail can never describe a write that rolled back.
"""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import get_db
from ..models import SiteMedia, SitePage, SitePageVersion
from ..permissions import SitePrincipal, require_site_permission
from ..schemas import (
    MediaCreate,
    MediaOut,
    PageCreate,
    PageOut,
    PageUpdate,
    PageVersionOut,
    PublishRequest,
    ReviewRequest,
    RollbackRequest,
)

router = APIRouter(prefix="/api/v1/site", tags=["site-content"])

PAGE_EDITABLE_STATUSES = frozenset({"draft", "rejected"})
VERSION_EDITABLE_STATUSES = frozenset({"draft", "rejected"})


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


def _locked_page(db: Session, principal: SitePrincipal, page_id: uuid.UUID) -> SitePage:
    page = db.get(SitePage, page_id, with_for_update=True)
    if page is None or page.deleted_at is not None:
        raise _not_found("site_page", page_id)
    if page.org_id != principal.org_id or page.site_id != principal.site_id:
        # Cross-tenant access is indistinguishable from a missing row.
        raise _not_found("site_page", page_id)
    return page


def _current_version(db: Session, page: SitePage) -> SitePageVersion:
    version = db.scalar(
        select(SitePageVersion).where(
            SitePageVersion.page_id == page.id,
            SitePageVersion.version_no == page.current_version_no,
        )
    )
    if version is None:  # pragma: no cover - guarded by the create path
        raise _not_found("site_page_version", page.current_version_no)
    return version


def _version(
    db: Session, page: SitePage, version_no: int
) -> SitePageVersion:
    version = db.scalar(
        select(SitePageVersion).where(
            SitePageVersion.page_id == page.id,
            SitePageVersion.version_no == version_no,
        )
    )
    if version is None:
        raise _not_found("site_page_version", version_no)
    return version


def _page_payload(page: SitePage, version: SitePageVersion | None = None) -> PageOut:
    versions = [PageVersionOut.model_validate(version)] if version is not None else []
    base = PageOut.model_validate(
        {
            "id": page.id,
            "org_id": page.org_id,
            "site_id": page.site_id,
            "slug": page.slug,
            "title": page.title,
            "status": page.status,
            "current_version_no": page.current_version_no,
            "published_version_no": page.published_version_no,
            "created_at": page.created_at,
            "updated_at": page.updated_at,
            "versions": versions,
        }
    )
    return base


@router.post("/pages", status_code=201, response_model=PageOut)
def create_page(
    payload: PageCreate,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.page.create")),
) -> PageOut:
    existing = db.scalar(
        select(SitePage).where(
            SitePage.org_id == principal.org_id,
            SitePage.site_id == principal.site_id,
            SitePage.slug == payload.slug,
            SitePage.deleted_at.is_(None),
        )
    )
    if existing is not None:
        raise _conflict("slug_exists", "a live page with this slug already exists", slug=payload.slug)

    page = SitePage(
        org_id=principal.org_id,
        site_id=principal.site_id,
        slug=payload.slug,
        title=payload.title,
        status="draft",
        current_version_no=1,
        created_by=principal.actor_id,
    )
    db.add(page)
    db.flush()
    version = SitePageVersion(
        org_id=principal.org_id,
        site_id=principal.site_id,
        page_id=page.id,
        version_no=1,
        title=payload.title,
        body_md=payload.body_md,
        status="draft",
        created_by=principal.actor_id,
    )
    db.add(version)
    db.flush()

    audit.record_audit(
        db,
        actor_id=principal.actor_id,
        org_id=principal.org_id,
        site_id=principal.site_id,
        action="site.page.create",
        target_type="site_page",
        target_id=page.id,
        before=None,
        after=audit.snapshot(page, audit.PAGE_FIELDS),
        ip=principal.ip,
        salt=principal.settings.ip_hash_salt,
        detail={"version_no": 1},
    )
    return _page_payload(page, version)


@router.get("/pages/{page_id}", response_model=PageOut)
def get_page(
    page_id: uuid.UUID,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.page.read")),
) -> PageOut:
    page = _locked_page(db, principal, page_id)
    versions = db.scalars(
        select(SitePageVersion)
        .where(SitePageVersion.page_id == page.id)
        .order_by(SitePageVersion.version_no)
    ).all()
    return PageOut.model_validate(
        {
            "id": page.id,
            "org_id": page.org_id,
            "site_id": page.site_id,
            "slug": page.slug,
            "title": page.title,
            "status": page.status,
            "current_version_no": page.current_version_no,
            "published_version_no": page.published_version_no,
            "created_at": page.created_at,
            "updated_at": page.updated_at,
            "versions": [PageVersionOut.model_validate(v) for v in versions],
        }
    )


@router.patch("/pages/{page_id}", response_model=PageOut)
def update_page(
    page_id: uuid.UUID,
    payload: PageUpdate,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.page.edit")),
) -> PageOut:
    page = _locked_page(db, principal, page_id)
    if page.status not in PAGE_EDITABLE_STATUSES:
        raise _conflict(
            "page_not_editable", "only draft or rejected pages can be edited", status=page.status
        )
    version = _current_version(db, page)
    if version.status not in VERSION_EDITABLE_STATUSES:
        raise _conflict(
            "version_not_editable", "current version is not editable", status=version.status
        )

    before = audit.snapshot(page, audit.PAGE_FIELDS) | {"body_md": version.body_md}
    if payload.title is not None:
        page.title = payload.title
        version.title = payload.title
    if payload.body_md is not None:
        version.body_md = payload.body_md
    version.status = "draft"

    db.flush()
    audit.record_audit(
        db,
        actor_id=principal.actor_id,
        org_id=principal.org_id,
        site_id=principal.site_id,
        action="site.page.edit",
        target_type="site_page",
        target_id=page.id,
        before=before,
        after=audit.snapshot(page, audit.PAGE_FIELDS) | {"body_md": version.body_md},
        ip=principal.ip,
        salt=principal.settings.ip_hash_salt,
        detail={"version_no": version.version_no},
    )
    return _page_payload(page, version)


@router.post("/pages/{page_id}/versions", status_code=201, response_model=PageOut)
def create_version(
    page_id: uuid.UUID,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.page.edit")),
) -> PageOut:
    """Open a new draft version from the current approved/published content."""
    page = _locked_page(db, principal, page_id)
    if page.status not in {"approved", "published"}:
        raise _conflict(
            "page_not_ready_for_new_version",
            "a new draft version can only be opened from an approved or published page",
            status=page.status,
        )
    source = _current_version(db, page)
    before = audit.snapshot(page, audit.PAGE_FIELDS)
    new_no = page.current_version_no + 1
    version = SitePageVersion(
        org_id=principal.org_id,
        site_id=principal.site_id,
        page_id=page.id,
        version_no=new_no,
        title=source.title,
        body_md=source.body_md,
        status="draft",
        created_by=principal.actor_id,
    )
    db.add(version)
    page.current_version_no = new_no
    page.status = "draft"
    db.flush()
    audit.record_audit(
        db,
        actor_id=principal.actor_id,
        org_id=principal.org_id,
        site_id=principal.site_id,
        action="site.page.create_version",
        target_type="site_page",
        target_id=page.id,
        before=before,
        after=audit.snapshot(page, audit.PAGE_FIELDS),
        ip=principal.ip,
        salt=principal.settings.ip_hash_salt,
        detail={"version_no": new_no, "copied_from": source.version_no},
    )
    return _page_payload(page, version)


@router.post("/media", status_code=201, response_model=MediaOut)
def upload_media(
    payload: MediaCreate,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.media.upload")),
) -> MediaOut:
    if payload.page_id is not None:
        page = db.get(SitePage, payload.page_id)
        if page is None or page.deleted_at is not None or page.org_id != principal.org_id:
            raise _not_found("site_page", payload.page_id)
    storage_key = payload.storage_key or f"{principal.site_id}/media/{uuid.uuid4().hex}"
    media = SiteMedia(
        org_id=principal.org_id,
        site_id=principal.site_id,
        page_id=payload.page_id,
        filename=payload.filename,
        content_type=payload.content_type,
        size_bytes=payload.size_bytes,
        storage_key=storage_key,
        created_by=principal.actor_id,
    )
    db.add(media)
    db.flush()
    audit.record_audit(
        db,
        actor_id=principal.actor_id,
        org_id=principal.org_id,
        site_id=principal.site_id,
        action="site.media.upload",
        target_type="site_media",
        target_id=media.id,
        before=None,
        after=audit.snapshot(media, audit.MEDIA_FIELDS),
        ip=principal.ip,
        salt=principal.settings.ip_hash_salt,
    )
    return MediaOut.model_validate(media)


@router.post("/pages/{page_id}/submit-review", response_model=PageOut)
def submit_review(
    page_id: uuid.UUID,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.page.submit_review")),
) -> PageOut:
    page = _locked_page(db, principal, page_id)
    if page.status not in PAGE_EDITABLE_STATUSES:
        raise _conflict(
            "page_not_submittable", "only draft or rejected pages can be submitted", status=page.status
        )
    version = _current_version(db, page)
    if version.status not in VERSION_EDITABLE_STATUSES:
        raise _conflict(
            "version_not_submittable", "this version is already in review", status=version.status
        )
    before = audit.snapshot(version, audit.VERSION_FIELDS)
    version.status = "submitted"
    version.submitted_by = principal.actor_id
    version.submitted_at = _now()
    page.status = "in_review"
    db.flush()
    audit.record_audit(
        db,
        actor_id=principal.actor_id,
        org_id=principal.org_id,
        site_id=principal.site_id,
        action="site.page.submit_review",
        target_type="site_page_version",
        target_id=version.id,
        before=before,
        after=audit.snapshot(version, audit.VERSION_FIELDS),
        ip=principal.ip,
        salt=principal.settings.ip_hash_salt,
        detail={"page_id": str(page.id), "version_no": version.version_no},
    )
    return _page_payload(page, version)


def _review(
    db: Session,
    principal: SitePrincipal,
    page_id: uuid.UUID,
    version_no: int,
    *,
    approve: bool,
    note: str | None,
) -> PageOut:
    page = _locked_page(db, principal, page_id)
    version = _version(db, page, version_no)
    if version.status != "submitted":
        raise _conflict(
            "version_not_in_review", "only a submitted version can be reviewed", status=version.status
        )

    self_review = version.submitted_by is not None and version.submitted_by == principal.actor_id
    if self_review and not principal.settings.allow_self_review:
        # No audit row: nothing was written.  The refusal itself is visible in
        # the access log; the audit trail only records committed writes.
        raise HTTPException(
            status_code=403,
            detail={
                "code": "self_review_forbidden",
                "message": "the submitter cannot review their own submitted version",
                "page_id": str(page.id),
                "version_no": version_no,
            },
        )

    before = audit.snapshot(version, audit.VERSION_FIELDS)
    version.status = "approved" if approve else "rejected"
    version.reviewed_by = principal.actor_id
    version.reviewed_at = _now()
    version.review_note = note
    page.status = "approved" if approve else "rejected"
    db.flush()
    audit.record_audit(
        db,
        actor_id=principal.actor_id,
        org_id=principal.org_id,
        site_id=principal.site_id,
        action="site.page.approve" if approve else "site.page.reject",
        target_type="site_page_version",
        target_id=version.id,
        before=before,
        after=audit.snapshot(version, audit.VERSION_FIELDS),
        ip=principal.ip,
        salt=principal.settings.ip_hash_salt,
        self_review=self_review,
        detail={"page_id": str(page.id), "version_no": version_no, "note": note},
    )
    return _page_payload(page, version)


@router.post("/pages/{page_id}/versions/{version_no}/approve", response_model=PageOut)
def approve_version(
    page_id: uuid.UUID,
    version_no: int,
    payload: ReviewRequest | None = None,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.page.approve")),
) -> PageOut:
    return _review(
        db,
        principal,
        page_id,
        version_no,
        approve=True,
        note=payload.note if payload else None,
    )


@router.post("/pages/{page_id}/versions/{version_no}/reject", response_model=PageOut)
def reject_version(
    page_id: uuid.UUID,
    version_no: int,
    payload: ReviewRequest | None = None,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.page.reject")),
) -> PageOut:
    return _review(
        db,
        principal,
        page_id,
        version_no,
        approve=False,
        note=payload.note if payload else None,
    )


@router.post("/pages/{page_id}/publish", response_model=PageOut)
def publish_page(
    page_id: uuid.UUID,
    payload: PublishRequest | None = None,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.page.publish")),
) -> PageOut:
    page = _locked_page(db, principal, page_id)
    version_no = (payload.version_no if payload else None) or page.current_version_no
    version = _version(db, page, version_no)
    if version.status != "approved":
        raise _conflict(
            "version_not_approved", "only an approved version can be published", status=version.status
        )

    before = audit.snapshot(page, audit.PAGE_FIELDS)
    previously_published = (
        _version(db, page, page.published_version_no)
        if page.published_version_no is not None and page.published_version_no != version_no
        else None
    )
    if previously_published is not None and previously_published.status == "published":
        previously_published.status = "superseded"
    version.status = "published"
    page.published_version_no = version.version_no
    page.status = "published"
    db.flush()
    audit.record_audit(
        db,
        actor_id=principal.actor_id,
        org_id=principal.org_id,
        site_id=principal.site_id,
        action="site.page.publish",
        target_type="site_page_version",
        target_id=version.id,
        before=before,
        after=audit.snapshot(page, audit.PAGE_FIELDS),
        ip=principal.ip,
        salt=principal.settings.ip_hash_salt,
        detail={"page_id": str(page.id), "version_no": version.version_no},
    )
    return _page_payload(page, version)


@router.post("/pages/{page_id}/rollback", response_model=PageOut)
def rollback_page(
    page_id: uuid.UUID,
    payload: RollbackRequest,
    db: Session = Depends(get_db),
    principal: SitePrincipal = Depends(require_site_permission("site.page.rollback")),
) -> PageOut:
    page = _locked_page(db, principal, page_id)
    target = _version(db, page, payload.version_no)
    if target.version_no == page.published_version_no:
        raise _conflict(
            "already_published",
            "the requested version is already the published one",
            version_no=target.version_no,
        )
    if target.status not in {"published", "approved", "superseded"}:
        raise _conflict(
            "version_not_restorable",
            "only a published, approved or superseded version can be restored",
            status=target.status,
        )

    before = audit.snapshot(page, audit.PAGE_FIELDS)
    if page.published_version_no is not None:
        current = _version(db, page, page.published_version_no)
        if current.status == "published":
            current.status = "superseded"
    target.status = "published"
    page.published_version_no = target.version_no
    page.status = "published"
    db.flush()
    audit.record_audit(
        db,
        actor_id=principal.actor_id,
        org_id=principal.org_id,
        site_id=principal.site_id,
        action="site.page.rollback",
        target_type="site_page_version",
        target_id=target.id,
        before=before,
        after=audit.snapshot(page, audit.PAGE_FIELDS),
        ip=principal.ip,
        salt=principal.settings.ip_hash_salt,
        detail={
            "page_id": str(page.id),
            "version_no": target.version_no,
            "note": payload.note,
        },
    )
    return _page_payload(page, target)
