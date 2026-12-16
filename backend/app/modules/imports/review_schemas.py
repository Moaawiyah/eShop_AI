"""Duplicate review API models (SHOP-061, FR-IMP-009, FR-IMP-017). Text is plain data."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.modules.imports.schemas import ImportPagination, ImportResponse, Model

CandidateStatus = Literal["pending", "confirmed_duplicate", "not_duplicate"]
Decision = Literal["confirmed_duplicate", "not_duplicate"]


class IncomingRow(Model):
    external_id: str
    name: str
    brand: str
    price_cents: int


class ExistingProduct(Model):
    product_id: int
    sku: str
    name: str
    price_cents: int


class DuplicateCandidateResponse(Model):
    id: int
    row: int
    status: CandidateStatus
    score: float = Field(description="Title similarity, 0 to 1.")
    incoming: IncomingRow
    existing: ExistingProduct
    decided_by: int | None
    decided_at: datetime | None
    retried_by: int | None = Field(description="Import that took the released record over.")


class DuplicateListResponse(Model):
    items: list[DuplicateCandidateResponse]
    pending: int = Field(description="Candidates of this import still waiting for a decision.")
    releasable: int = Field(description="Released rows (not a duplicate) awaiting a record retry.")
    pagination: ImportPagination


class DuplicateDecision(Model):
    decision: Decision


class RetryRecordsResponse(Model):
    retry: ImportResponse
    created: bool
