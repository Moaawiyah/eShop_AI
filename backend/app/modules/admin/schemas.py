"""Admin API request and response models (strict: unknown fields are rejected)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AdminPagination(Model):
    page: int
    page_size: int
    total_items: int
    total_pages: int


class AdminUserResponse(Model):
    id: int
    email: str
    display_name: str
    is_active: bool
    roles: list[str] = Field(description="Back-office roles; empty for a customer.")


class AdminUserListResponse(Model):
    items: list[AdminUserResponse]
    pagination: AdminPagination


class AuditActorResponse(Model):
    id: int
    email: str
    display_name: str


class AuditEventResponse(Model):
    id: int
    occurred_at: datetime
    actor: AuditActorResponse | None = Field(description="None for system actors.")
    actor_label: str = Field(description="`user:<id>` or `system:<name>`.")
    action: str
    target_type: str
    target_id: str
    changes: dict[str, Any] = Field(description="`{field: {before, after}}`, secrets redacted.")
    correlation_id: str | None


class AuditListResponse(Model):
    items: list[AuditEventResponse]
    pagination: AdminPagination
