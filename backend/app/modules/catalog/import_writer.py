"""Public catalog import interface (SHOP-055, FR-IMP-005/006/008/010; ARCHITECTURE 3.3).

`CatalogImportWriter.plan` reports what an import would do and writes nothing (dry run,
AC-021); `apply` performs it. Both ask `import_decision` for each row's verdict in file order,
and both keep the unique keys current as rows take and release them, so they agree for the same
catalog. A catalog that changes between the two is judged as it is when `apply` runs.

A new product whose title is similar to an existing one (same brand and category, another
source) is held as a probable duplicate for review when a `SimilarityPolicy` is given (SHOP-061).

`apply` never commits: the caller owns the transaction, one per batch. Each row runs in a
savepoint, so a database conflict fails that row only. A price change inserts exactly one
`price_history` row. Updates never change the SKU, slug or status.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.admin_repository import AdminCatalogRepository
from app.modules.catalog.import_decision import failed, refusal
from app.modules.catalog.import_directory import ImportDirectory
from app.modules.catalog.import_keys import brand_slug
from app.modules.catalog.import_models import (
    ImportAction,
    ProductUpsert,
    RowOutcome,
    SimilarityPolicy,
)
from app.modules.catalog.import_rows import RowWriter
from app.modules.catalog.import_similarity import most_similar
from app.modules.catalog.import_state import CHUNK, Lookups, load_lookups, sku_of

PLAN_CHUNK = 500  # products a dry run holds in memory at a time


class CatalogImportWriter:
    def __init__(
        self,
        session: AsyncSession,
        source: str,
        similarity: SimilarityPolicy | None = None,
    ) -> None:
        self._session = session
        self._source = source
        self._similarity = similarity
        self._repository = AdminCatalogRepository(session)

    async def directory(self) -> ImportDirectory:
        return await ImportDirectory.load(self._repository)

    async def plan(self, rows: Sequence[ProductUpsert]) -> list[RowOutcome]:
        """What `apply` would do for `rows` (a whole file), without writing anything."""
        return await self._run(rows, None, apply=False)

    async def apply(self, rows: Sequence[ProductUpsert], now: datetime) -> list[RowOutcome]:
        """One batch of at most `CHUNK` rows, so that one ordered query takes all its locks."""
        if len(rows) > CHUNK:
            raise ValueError(f"an import batch holds at most {CHUNK} rows")
        return await self._run(rows, now, apply=True)

    async def _run(
        self, rows: Sequence[ProductUpsert], now: datetime | None, *, apply: bool
    ) -> list[RowOutcome]:
        if not rows:
            return []
        directory = await self.directory()
        lookups = Lookups()
        size = len(rows) if apply else PLAN_CHUNK
        outcomes: list[RowOutcome] = []
        for start in range(0, len(rows), size):
            part = rows[start : start + size]
            await load_lookups(self._session, self._source, part, lock=apply, into=lookups)
            writer = RowWriter(self._session, self._repository, self._source, lookups, now)
            await writer.preload(part)
            for row in part:
                outcomes.append(await self._one(row, writer, lookups, directory, apply=apply))
            await writer.finish()
        return outcomes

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
            return failed(row, "The category does not exist or is archived.")
        existing = lookups.by_external.get(row.external_id)
        sku = sku_of(row)
        if (refused := refusal(row, lookups, existing, sku)) is not None:
            return refused
        if existing is None and (held := await self._similar(row, category.id, lookups)):
            return held
        if not apply:
            return writer.preview(row, category, existing, sku)
        try:
            async with self._session.begin_nested():
                return await writer.write(row, category, existing, sku)
        except IntegrityError:  # another writer took a key after it was read
            reason = "The row conflicts with an existing product."
        except DataError:
            reason = "The row has a value the database cannot store."
        if existing is not None:  # the rollback expired it; later rows still read it
            await self._session.refresh(existing)
        return failed(row, reason)

    async def _similar(
        self, row: ProductUpsert, category_id: int, lookups: Lookups
    ) -> RowOutcome | None:
        """Hold a new product that looks like an existing one; reviewed rows are let through."""
        policy = self._similarity
        brand_id = lookups.brand_ids.get(brand_slug(row.brand))
        if policy is None or row.row_number in policy.released:
            return None
        if brand_id is None or brand_id < 0:  # a new brand has no products to resemble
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
