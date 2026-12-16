"""Row problems found while analysing a file (FR-IMP-004). Reasons are fixed texts that name
the field and the rule; they never echo the untrusted cell value."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.modules.catalog.import_models import ProductUpsert


class IssueKind(StrEnum):
    INVALID = "invalid"  # the row cannot be imported: counted as failed
    DUPLICATE = "duplicate"  # the row repeats another product: skipped
    CONFLICT = "conflict"  # a database conflict while writing: counted as failed


@dataclass(frozen=True, slots=True)
class RowIssue:
    row_number: int
    kind: IssueKind
    field: str | None
    reason: str


@dataclass(frozen=True, slots=True)
class Analysis:
    """Valid rows ready for the catalog, plus everything that was set aside."""

    upserts: list[ProductUpsert]
    issues: list[RowIssue]
    unknown_columns: list[str]
    total_rows: int

    @property
    def invalid_count(self) -> int:
        return sum(1 for i in self.issues if i.kind is IssueKind.INVALID)

    @property
    def duplicate_count(self) -> int:
        return sum(1 for i in self.issues if i.kind is IssueKind.DUPLICATE)
