"""Product import settings (SHOP-055, NFR-SEC-011, FR-IMP-002..005)."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings

MAX_UPLOAD_CEILING = 10 * 1024 * 1024  # the parsers in `app.integrations.product_data` stop here


class ImportSettings(BaseSettings):
    # Upload size limit, enforced while the body streams in (default 10 MB, NFR-SEC-011).
    import_max_upload_bytes: int = Field(default=MAX_UPLOAD_CEILING, ge=1024, le=MAX_UPLOAD_CEILING)
    # Rows written per transaction by the `import_products` job.
    import_batch_size: int = Field(default=100, ge=1, le=1000)
    # Row problems and duplicates listed in a dry-run response (counts are always complete).
    import_report_max_rows: int = Field(default=1000, ge=10, le=10_000)
    # Uploaded files that were never confirmed are deleted after this many hours.
    import_staged_retention_hours: int = Field(default=24, ge=1, le=720)
    # Unconfirmed uploads kept per user (the oldest are deleted first).
    import_staged_max_per_user: int = Field(default=10, ge=1, le=100)
    # Title similarity (pg_trgm, 0.3-1) from which a new product is held as a probable duplicate
    # for manual review instead of being imported (SHOP-061, FR-IMP-009). Never merged.
    import_fuzzy_threshold: float = Field(default=0.8, ge=0.3, le=1.0)
