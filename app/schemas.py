"""Request/response shapes for the site back office API."""

from __future__ import annotations

import datetime as dt
import uuid

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PageCreate(BaseModel):
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9][a-z0-9-]*$")
    title: str = Field(min_length=1, max_length=200)
    body_md: str = Field(default="")


class PageUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body_md: str | None = None


class PageVersionOut(ORMModel):
    id: uuid.UUID
    version_no: int
    title: str
    body_md: str
    status: str
    submitted_by: uuid.UUID | None
    submitted_at: dt.datetime | None
    reviewed_by: uuid.UUID | None
    reviewed_at: dt.datetime | None
    review_note: str | None


class PageOut(ORMModel):
    id: uuid.UUID
    org_id: uuid.UUID
    site_id: uuid.UUID
    slug: str
    title: str
    status: str
    current_version_no: int
    published_version_no: int | None
    created_at: dt.datetime
    updated_at: dt.datetime
    versions: list[PageVersionOut] = Field(default_factory=list)


class ReviewRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class PublishRequest(BaseModel):
    version_no: int | None = Field(default=None, ge=1)


class RollbackRequest(BaseModel):
    version_no: int = Field(ge=1)
    note: str | None = Field(default=None, max_length=2000)


class MediaCreate(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=1, max_length=120)
    size_bytes: int = Field(ge=0, le=200 * 1024 * 1024)
    storage_key: str | None = Field(default=None, max_length=255)
    page_id: uuid.UUID | None = None


class MediaOut(ORMModel):
    id: uuid.UUID
    page_id: uuid.UUID | None
    filename: str
    content_type: str
    size_bytes: int
    storage_key: str
    created_at: dt.datetime


class VisitSlotUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=120)
    starts_at: dt.datetime | None = None
    ends_at: dt.datetime | None = None
    capacity: int | None = Field(default=None, ge=0, le=10000)
    is_open: bool | None = None


class VisitSlotOut(ORMModel):
    id: uuid.UUID
    label: str
    starts_at: dt.datetime
    ends_at: dt.datetime
    capacity: int
    is_open: bool
    updated_at: dt.datetime


class LeadOut(ORMModel):
    id: uuid.UUID
    sync_status: str
    retry_count: int
    last_error: str | None
    last_attempt_at: dt.datetime | None


class ApplicationDeleteRequest(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class ApplicationOut(ORMModel):
    id: uuid.UUID
    status: str
    deleted_at: dt.datetime | None
    note: str | None


class PrivacyPolicyPublish(BaseModel):
    version: str = Field(min_length=1, max_length=32, pattern=r"^[0-9A-Za-z._-]+$")
    content_md: str = Field(min_length=1)
    effective_at: dt.datetime


class PrivacyPolicyOut(ORMModel):
    id: uuid.UUID
    version: str
    effective_at: dt.datetime
    is_current: bool
    created_at: dt.datetime


class AuditLogOut(ORMModel):
    id: uuid.UUID
    actor_id: uuid.UUID
    action: str
    target_type: str
    target_id: uuid.UUID
    before_hash: str | None
    after_hash: str | None
    ip_hash: str
    self_review: bool
    detail: dict | None
    created_at: dt.datetime
