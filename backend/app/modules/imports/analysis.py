"""File analysis shared by the dry run and the job (AC-021, AC-023): validate every row, then set
aside rows that repeat an earlier row of the same file (external ID, GTIN as GTIN-14, then
brand + MPN).
The first occurrence wins; the repeat is reported as a duplicate and skipped (FR-IMP-008)."""

from __future__ import annotations

from app.integrations.product_data.models import ParsedFile
from app.modules.catalog.import_keys import brand_slug, gtin14
from app.modules.catalog.import_models import ImportAction, ProductUpsert, RowOutcome
from app.modules.imports.issues import Analysis, IssueKind, RowIssue
from app.modules.imports.validation import RowValidator, unknown_columns


def analyze(parsed: ParsedFile, validator: RowValidator) -> Analysis:
    issues = [RowIssue(e.row_number, IssueKind.INVALID, None, e.message) for e in parsed.errors]
    valid: list[ProductUpsert] = []
    columns: set[str] = set()
    for row in parsed.rows:
        columns.update(row.values)
        result = validator.validate(row)
        if isinstance(result, ProductUpsert):
            valid.append(result)
        else:
            issues.extend(result)
    kept, repeats = _drop_repeats(valid)
    issues.extend(repeats)
    issues.sort(key=lambda i: (i.row_number, i.field or ""))
    total = len(parsed.rows) + len(parsed.errors)
    return Analysis(kept, issues, unknown_columns(columns), total)


def _drop_repeats(rows: list[ProductUpsert]) -> tuple[list[ProductUpsert], list[RowIssue]]:
    first: dict[tuple[str, str], int] = {}
    kept: list[ProductUpsert] = []
    repeats: list[RowIssue] = []
    for row in rows:
        keys = [("external_id", row.external_id)]
        if row.gtin:
            keys.append(("gtin", gtin14(row.gtin)))
        if row.mpn:
            keys.append(("brand_mpn", f"{brand_slug(row.brand)}\x00{row.mpn}"))
        earlier = next((first[k] for k in keys if k in first), None)
        if earlier is None:
            kept.append(row)
            first.update(dict.fromkeys(keys, row.row_number))
            continue
        kind = next(k[0] for k in keys if k in first)
        label = {"external_id": "external_id", "gtin": "GTIN", "brand_mpn": "brand + MPN"}[kind]
        repeats.append(
            RowIssue(
                row.row_number,
                IssueKind.DUPLICATE,
                kind if kind != "brand_mpn" else "mpn",
                f"Same {label} as row {earlier} of this file.",
            )
        )
    return kept, repeats


def issue_of(outcome: RowOutcome) -> RowIssue | None:
    """The row problem a catalog outcome stands for (None when the row was written or unchanged)."""
    if outcome.action is ImportAction.DUPLICATE:
        reason = f"{outcome.reason} Existing SKU: {outcome.matched_sku}."
        field = (
            "gtin" if outcome.duplicate_kind and outcome.duplicate_kind.value == "gtin" else "mpn"
        )
        return RowIssue(outcome.row_number, IssueKind.DUPLICATE, field, reason)
    if outcome.action is ImportAction.FAILED:
        return RowIssue(outcome.row_number, IssueKind.CONFLICT, None, outcome.reason or "Failed.")
    return None
