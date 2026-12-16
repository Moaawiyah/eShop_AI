"""Import tables (SHOP-055). Private to the imports module; other code uses `service`."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base

STATUSES = "'queued','running','succeeded','partially_succeeded','failed','cancelled'"


class ImportFile(Base):
    """An uploaded file kept between dry run and confirmation (and for retries)."""

    __tablename__ = "import_files"
    __table_args__ = (
        CheckConstraint("file_format IN ('csv','json')", name="format"),
        Index("ix_import_files_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    sha256: Mapped[str] = mapped_column(Text)
    filename: Mapped[str] = mapped_column(Text)
    file_format: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(Integer)
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ImportJob(Base):
    __tablename__ = "import_jobs"
    __table_args__ = (
        CheckConstraint(f"status IN ({STATUSES})", name="status_valid"),
        UniqueConstraint("job_id"),
        Index("ix_import_jobs_status_created_at", "status", "created_at"),
        Index(
            "uq_import_jobs_file_id_original",
            "file_id",
            unique=True,
            postgresql_where=text("retry_of IS NULL"),
        ),
        Index("ix_import_jobs_retry_of", "retry_of"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"))
    file_id: Mapped[int] = mapped_column(ForeignKey("import_files.id"))
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    source: Mapped[str] = mapped_column(Text)
    filename: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    total_rows: Mapped[int | None] = mapped_column(Integer)
    created_count: Mapped[int] = mapped_column(Integer, server_default="0")
    updated_count: Mapped[int] = mapped_column(Integer, server_default="0")
    skipped_count: Mapped[int] = mapped_column(Integer, server_default="0")
    failed_count: Mapped[int] = mapped_column(Integer, server_default="0")
    retry_of: Mapped[int | None] = mapped_column(ForeignKey("import_jobs.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImportJobError(Base):
    __tablename__ = "import_job_errors"
    __table_args__ = (
        CheckConstraint("kind IN ('invalid','duplicate','conflict')", name="kind"),
        Index("ix_import_job_errors_import_job_id_row_number", "import_job_id", "row_number"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    import_job_id: Mapped[int] = mapped_column(ForeignKey("import_jobs.id", ondelete="CASCADE"))
    row_number: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(Text)
    field: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)


class DuplicateCandidate(Base):
    """An imported row held because its title resembles an existing product (SHOP-061)."""

    __tablename__ = "import_duplicate_candidates"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','confirmed_duplicate','not_duplicate')", name="status"
        ),
        CheckConstraint(
            "score >= 0 AND score <= 1 AND incoming_price_cents >= 0"
            " AND candidate_price_cents >= 0",
            name="values",
        ),
        CheckConstraint(
            "(status = 'pending') = (decided_at IS NULL AND decided_by IS NULL)", name="decided"
        ),
        UniqueConstraint("import_job_id", "row_number"),
        Index("ix_import_duplicate_candidates_job_status", "import_job_id", "status", "row_number"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    import_job_id: Mapped[int] = mapped_column(ForeignKey("import_jobs.id", ondelete="CASCADE"))
    row_number: Mapped[int] = mapped_column(Integer)
    incoming_external_id: Mapped[str] = mapped_column(Text)
    incoming_name: Mapped[str] = mapped_column(Text)
    incoming_brand: Mapped[str] = mapped_column(Text)
    incoming_price_cents: Mapped[int] = mapped_column(Integer)
    candidate_product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    candidate_sku: Mapped[str] = mapped_column(Text)
    candidate_name: Mapped[str] = mapped_column(Text)
    candidate_price_cents: Mapped[int] = mapped_column(Integer)
    score: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retry_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_jobs.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
