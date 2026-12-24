"""Public catalog import interface (SHOP-055, FR-IMP-005/006/008/010; ARCHITECTURE 3.3).

`CatalogImportWriter.plan` reports what an import would do and writes nothing (dry run,
AC-021); `apply` performs it. Both use the same decision rules, in this order per row:

1. a product with the same `(source, external_id)` is the one to update (idempotent upsert);
2. another product with the same GTIN, then the same brand + MPN, makes the row a duplicate:
   it is skipped and reported, never merged (FR-IMP-008);
3. a new product whose title is similar to an existing one (same brand and category, another
   source) is held as a probable duplicate for review when a `SimilarityPolicy` is given (SHOP-061);
4. otherwise a product is created (draft or active as asked; a new product gets a zero-stock row).

`apply` never commits: the caller owns the transaction, one per batch. Each row runs in a
savepoint, so a database conflict fails that row only. A price change inserts exactly one
`price_history` row. Updates never change the SKU, slug or status.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.admin_repository import AdminCatalogRepository
from app.modules.catalog.import_directory import ImportDirectory
from app.modules.catalog.import_keys import derive_sku
from app.modules.catalog.import_models import (
    DuplicateKind,
    ImportAction,
    ProductUpsert,
    RowOutcome,
    SimilarityPolicy,
)
from app.modules.catalog.import_rows import RowWriter, brand_key
from app.modules.catalog.import_similarity import most_similar
from app.modules.catalog.import_state import Lookups, load_lookups
from app.modules.catalog.models import Product


class CatalogImportWriter:
    def __init__(
        self,
        session: AsyncSession,
        source: str,
        similarity: SimilarityPolicy | None = None,
        *,
        authoritative: bool = False,
    ) -> None:
        """`authoritative` (the `realworld` profile): the file is the whole truth about a
        product, so facts it no longer states are removed; photographs are handled by the caller."""
        self._session = session
        self._source = source
        self._similarity = similarity
        self._authoritative = authoritative
        self._repository = AdminCatalogRepository(session)

    async def directory(self) -> ImportDirectory:
        return await ImportDirectory.load(self._repository)

    async def plan(self, rows: Sequence[ProductUpsert]) -> list[RowOutcome]:
        """What `apply` would do for `rows`, without writing anything."""
        return await self._run(rows, None, apply=False)

    async def apply(self, rows: Sequence[ProductUpsert], now: datetime) -> list[RowOutcome]:
        return await self._run(rows, now, apply=True)

    async def _run(
        self, rows: Sequence[ProductUpsert], now: datetime | None, *, apply: bool
    ) -> list[RowOutcome]:
        if not rows:
            return []
        directory = await self.directory()
        lookups = await self._lookups(rows, lock=apply)
        writer = RowWriter(
            self._session,
            self._repository,
            self._source,
            lookups,
            now,
            authoritative=self._authoritative,
        )
        await writer.preload(rows)
        outcomes: list[RowOutcome] = []
        for row in rows:
            outcomes.append(await self._one(row, writer, lookups, directory, apply=apply))
        await writer.finish()
        return outcomes

    async def _lookups(self, rows: Sequence[ProductUpsert], *, lock: bool) -> Lookups:
        return await load_lookups(
            self._session,
            self._source,
            {r.external_id for r in rows},
            {r.gtin for r in rows if r.gtin},
            {brand_key(r) for r in rows},
            {(brand_key(r), r.mpn) for r in rows if r.mpn},
            {r.sku or derive_sku(r.source, r.external_id) for r in rows},
            lock=lock,
        )

    async def _one(
        self,
        row: ProductUpsert,
        writer: RowWriter,
        lookups: Lookups,
        directory: ImportDirectory,
        *,
        apply: bool,
    ) -> RowOutcome:
        category = directory.category(row.category_slug)
        if category is None:
            return _failed(row, "The category does not exist or is archived.")
        existing = lookups.by_external.get(row.external_id)
        duplicate = _duplicate(row, lookups, existing)
        if duplicate is not None:
            return duplicate
        sku = row.sku or derive_sku(row.source, row.external_id)
        if existing is None and (owner := lookups.sku_owner.get(sku)) is not None:
            return _failed(row, "The SKU is already used by another product.", owner.sku)
        if existing is None and (held := await self._similar(row, category.id, lookups)):
            return held
        if not apply:
            return writer.preview(row, category, existing)
        try:
            async with self._session.begin_nested():
                return await writer.write(row, category, existing, sku)
        except IntegrityError:
            return _failed(row, "The row conflicts with an existing product.")

    async def _similar(
        self, row: ProductUpsert, category_id: int, lookups: Lookups
    ) -> RowOutcome | None:
        """Hold a new product that looks like an existing one; reviewed rows are let through."""
        policy = self._similarity
        brand_id = lookups.brand_ids.get(brand_key(row))
        if policy is None or brand_id is None or row.row_number in policy.released:
            return None
        found = await most_similar(
            self._session,
            title=row.name,
            brand_id=brand_id,
            category_id=category_id,
            source=self._source,
            threshold=policy.threshold,
        )
        if found is None:
            return None
        reason = f"Similar title to existing product {found.sku} ({found.score:.2f})."
        return RowOutcome(
            row.row_number,
            ImportAction.PROBABLE_DUPLICATE,
            matched_sku=found.sku,
            reason=reason,
            similar=found,
        )


def _failed(row: ProductUpsert, reason: str, matched_sku: str | None = None) -> RowOutcome:
    return RowOutcome(row.row_number, ImportAction.FAILED, reason=reason, matched_sku=matched_sku)


def _duplicate(row: ProductUpsert, lookups: Lookups, existing: Product | None) -> RowOutcome | None:
    """GTIN first, then brand + MPN; the product being updated is not its own duplicate."""
    kinds: list[tuple[DuplicateKind, Product | None]] = [
        (DuplicateKind.GTIN, lookups.by_gtin.get(row.gtin) if row.gtin else None),
        (
            DuplicateKind.BRAND_MPN,
            lookups.by_brand_mpn.get((lookups.brand_ids.get(brand_key(row), -1), row.mpn or ""))
            if row.mpn
            else None,
        ),
    ]
    for kind, other in kinds:
        if other is not None and (existing is None or other.id != existing.id):
            return RowOutcome(
                row.row_number,
                ImportAction.DUPLICATE,
                duplicate_kind=kind,
                matched_sku=other.sku,
                reason=f"Same {kind.value.replace('_', ' + ').upper()} as an existing product.",
            )
    return None
