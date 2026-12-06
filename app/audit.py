"""Audit trail writer.

Every successful back-office write goes through :func:`record_audit` inside the
same transaction as the business change, so a rolled back write leaves no audit
row and a committed write leaves exactly one.  The row stores only hashes of
the before/after snapshots and a salted hash of the client IP: the audit table
never becomes a second copy of personal data.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy.orm import Session

from .models import SiteAuditLog

_EMPTY = ""


def canonical_json(payload: Any) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def content_hash(payload: Any | None) -> str | None:
    if payload is None:
        return None
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def ip_hash(ip: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{ip}".encode("utf-8")).hexdigest()


def snapshot(obj: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    return {field: getattr(obj, field) for field in fields}


PAGE_FIELDS = ("id", "slug", "title", "status", "current_version_no", "published_version_no")
VERSION_FIELDS = (
    "id",
    "page_id",
    "version_no",
    "title",
    "body_md",
    "status",
    "submitted_by",
    "reviewed_by",
)
MEDIA_FIELDS = ("id", "page_id", "filename", "content_type", "size_bytes", "storage_key")
SLOT_FIELDS = ("id", "label", "starts_at", "ends_at", "capacity", "is_open")
LEAD_FIELDS = ("id", "sync_status", "retry_count", "last_error", "last_attempt_at")
APPLICATION_FIELDS = ("id", "status", "deleted_at", "note")
POLICY_FIELDS = ("id", "version", "effective_at", "is_current")


def record_audit(
    db: Session,
    *,
    actor_id: uuid.UUID,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    action: str,
    target_type: str,
    target_id: uuid.UUID,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    ip: str,
    salt: str,
    self_review: bool = False,
    detail: dict[str, Any] | None = None,
) -> SiteAuditLog:
    entry = SiteAuditLog(
        org_id=org_id,
        site_id=site_id,
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        before_hash=content_hash(before),
        after_hash=content_hash(after),
        ip_hash=ip_hash(ip, salt),
        self_review=self_review,
        detail=detail,
    )
    db.add(entry)
    db.flush()
    return entry
