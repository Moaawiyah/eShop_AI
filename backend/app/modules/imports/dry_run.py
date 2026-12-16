"""The dry run (FR-IMP-003, AC-021): validate a parsed file against the catalog and report what an
import would do. It reads the catalog through `CatalogImportWriter.plan` and writes nothing."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.product_data.models import ParsedFile
from app.modules.catalog import CatalogImportWriter
from app.modules.catalog.import_models import ImportAction, ProductUpsert
from app.modules.imports.analysis import analyze, issue_of
from app.modules.imports.issues import IssueKind, RowIssue
from app.modules.imports.validation import RowValidator

PLAN_BATCH = 500


@dataclass(frozen=True, slots=True)
class DryRunResult:
    total_rows: int
    valid_rows: int
    would_create: int
    would_update: int
    would_skip: int
    duplicate_rows: int
    invalid_rows: int
    issues: list[RowIssue]
    unknown_columns: list[str]


async def dry_run(
    session: AsyncSession, source: str, parsed: ParsedFile, image_hosts: Collection[str]
) -> DryRunResult:
    writer = CatalogImportWriter(session, source)
    analysis = analyze(parsed, RowValidator(source, await writer.directory(), image_hosts))
    issues = list(analysis.issues)
    actions: list[ImportAction] = []
    for batch in _chunks(analysis.upserts, PLAN_BATCH):
        for outcome in await writer.plan(batch):
            actions.append(outcome.action)
            if (issue := issue_of(outcome)) is not None:
                issues.append(issue)
    issues.sort(key=lambda i: (i.row_number, i.field or ""))
    return DryRunResult(
        total_rows=analysis.total_rows,
        valid_rows=len(analysis.upserts),
        would_create=actions.count(ImportAction.CREATED),
        would_update=actions.count(ImportAction.UPDATED),
        would_skip=actions.count(ImportAction.UNCHANGED),
        duplicate_rows=sum(1 for i in issues if i.kind is IssueKind.DUPLICATE),
        invalid_rows=sum(1 for i in issues if i.kind is not IssueKind.DUPLICATE),
        issues=issues,
        unknown_columns=analysis.unknown_columns,
    )


def _chunks(rows: Sequence[ProductUpsert], size: int) -> list[Sequence[ProductUpsert]]:
    return [rows[start : start + size] for start in range(0, len(rows), size)]
