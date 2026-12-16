"""Price synchronization API models (SHOP-059). Prices are integer USD cents."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.imports.schemas import ImportPagination

ApprovalStatus = Literal["pending", "approved", "rejected", "superseded"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PriceSyncRunResponse(Model):
    id: int
    slot_start: datetime
    trigger: Literal["scheduled", "manual"]
    source: str
    simulated: bool = Field(description="True: the prices are simulated, never market data.")
    threshold_percent: int
    examined: int
    applied: int = Field(description="Changes within the threshold, applied at once.")
    held: int = Field(description="Changes above the threshold, waiting for approval.")
    unchanged: int
    created_at: datetime


class PriceSyncRunListResponse(Model):
    items: list[PriceSyncRunResponse]
    pending_approvals: int
    threshold_percent: int
    schedule_enabled: bool


class PriceApprovalResponse(Model):
    id: int
    run_id: int
    product_id: int
    product_sku: str | None
    product_name: str | None
    old_cents: int
    proposed_cents: int
    change_pct: float = Field(description="Signed percent change (a display value, not money).")
    source: str
    simulated: bool
    status: ApprovalStatus
    decided_by: int | None
    decided_at: datetime | None
    created_at: datetime


class PriceApprovalListResponse(Model):
    items: list[PriceApprovalResponse]
    pagination: ImportPagination


class PriceSyncRequestResponse(Model):
    job_id: int
    slot_start: datetime
    already_requested: bool = Field(description="True: this window's run was requested before.")
