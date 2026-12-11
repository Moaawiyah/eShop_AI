"""Back-office customer API models (FR-ADM-009). The LIST carries masked personal fields only."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from app.modules.admin.schemas import AdminPagination, Model


class CustomerSummaryResponse(Model):
    id: int
    masked_email: str = Field(
        description="e.g. `j***@example.test`; the full email is in the detail."
    )
    masked_name: str = Field(description="e.g. `A*** L***`.")
    is_active: bool
    created_at: datetime


class CustomerListResponse(Model):
    items: list[CustomerSummaryResponse]
    pagination: AdminPagination


class CustomerAddressResponse(Model):
    """Street lines and the recipient name are deliberately omitted."""

    id: int
    city: str
    region: str | None
    postal_code: str
    country_code: str
    is_default: bool


class CustomerDetailResponse(Model):
    id: int
    email: str
    display_name: str
    is_active: bool
    is_staff: bool = Field(description="True for a back-office account (not in the list).")
    created_at: datetime
    order_count: int = Field(description="Orders placed, whatever their status.")
    total_spent_cents: int = Field(description="Paid, processing, shipped and delivered orders.")
    addresses: list[CustomerAddressResponse]
