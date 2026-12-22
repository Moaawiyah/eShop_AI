"""Products, typed specifications and images (FR-CAT-004, FR-CAT-006, FR-IMP-006).

Prices are integer USD cents (ADR-0005). `search_text` is maintained by the
catalog writers; `search_vector` is generated from it by PostgreSQL (ADR-0011).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base

HTTPS_OR_NULL = "source_url IS NULL OR source_url LIKE 'https://%'"


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("status IN ('draft', 'active', 'archived')", name="status_allowed"),
        CheckConstraint("price_cents >= 0", name="price_non_negative"),
        CheckConstraint(
            "list_price_cents IS NULL OR list_price_cents >= price_cents", name="list_price_valid"
        ),
        CheckConstraint("rating_count >= 0", name="rating_count_non_negative"),
        CheckConstraint("rating_average BETWEEN 1 AND 5", name="rating_average_range"),
        CheckConstraint("(rating_count = 0) = (rating_average IS NULL)", name="rating_consistent"),
        CheckConstraint("slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="slug_format"),
        CheckConstraint("gtin ~ '^[0-9]{8,14}$'", name="gtin_format"),
        CheckConstraint(HTTPS_OR_NULL, name="source_url_https"),
        UniqueConstraint("source", "external_id"),
        # Category listings filtered by status (ARCHITECTURE 7.4).
        Index("ix_products_category_id_status", "category_id", "status"),
        Index("ix_products_brand_id", "brand_id"),
        # Price range filters and price sorting (ARCHITECTURE 7.4).
        Index("ix_products_price_cents", "price_cents"),
        # Keyword search: prefix full-text matching and ranking (ADR-0011).
        Index("ix_products_search_vector", "search_vector", postgresql_using="gin"),
        # Keyword search: trigram word similarity for typos (ADR-0011).
        Index(
            "ix_products_search_text_trgm",
            "search_text",
            postgresql_using="gin",
            postgresql_ops={"search_text": "gin_trgm_ops"},
        ),
        # Optional identifiers are unique where present (ARCHITECTURE 7.3).
        Index("uq_products_gtin", "gtin", unique=True, postgresql_where="gtin IS NOT NULL"),
        Index(
            "uq_products_brand_id_mpn",
            "brand_id",
            "mpn",
            unique=True,
            postgresql_where="mpn IS NOT NULL",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    sku: Mapped[str] = mapped_column(Text, unique=True)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"))
    brand_id: Mapped[int] = mapped_column(ForeignKey("brands.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, server_default="")
    mpn: Mapped[str | None] = mapped_column(Text)
    gtin: Mapped[str | None] = mapped_column(Text)
    price_cents: Mapped[int] = mapped_column(Integer)
    list_price_cents: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    source: Mapped[str] = mapped_column(Text)
    external_id: Mapped[str] = mapped_column(Text)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Where a real product's identity was verified (SHOP-128); NULL in the synthetic catalog.
    source_name: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    verified_on: Mapped[date | None] = mapped_column(Date)
    # The photograph the latest verified import wants; an older queued job stores nothing.
    photograph_ref: Mapped[str | None] = mapped_column(Text)
    rating_average: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    rating_count: Mapped[int] = mapped_column(Integer, server_default="0")
    search_text: Mapped[str] = mapped_column(Text, server_default="")
    # Never loaded with products; used only inside search queries.
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english'::regconfig, search_text)", persisted=True),
        deferred=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProductSpec(Base):
    """One typed value per product and attribute; exactly one value column is set."""

    __tablename__ = "product_specs"
    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(value_numeric, value_text, value_bool) = 1", name="one_value"
        ),
        CheckConstraint(HTTPS_OR_NULL, name="source_url_https"),
        # Facet counts and attribute filters (ARCHITECTURE 7.4).
        Index("ix_product_specs_attribute_id_value_numeric", "attribute_id", "value_numeric"),
        Index("ix_product_specs_attribute_id_value_text", "attribute_id", "value_text"),
    )

    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), primary_key=True
    )
    attribute_id: Mapped[int] = mapped_column(
        ForeignKey("category_attributes.id", ondelete="RESTRICT"), primary_key=True
    )
    value_numeric: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    value_text: Mapped[str | None] = mapped_column(Text)
    value_bool: Mapped[bool | None]
    source_url: Mapped[str | None] = mapped_column(Text)  # the page the value was verified against


class ProductImage(Base):
    """Image reference with licence and attribution (storage decided by UD-09)."""

    __tablename__ = "product_images"
    __table_args__ = (
        CheckConstraint("position >= 0", name="position_non_negative"),
        CheckConstraint(
            "(sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$')"
            " AND (source_url_hash IS NULL OR source_url_hash ~ '^[0-9a-f]{64}$')",
            name="hashes_are_sha256",
        ),
        CheckConstraint(
            "source_page_url IS NULL OR source_page_url LIKE 'https://%'",
            name="source_page_url_https",
        ),
        UniqueConstraint("product_id", "position"),
        Index(
            "uq_product_images_product_id_source_url_hash",
            "product_id",
            "source_url_hash",
            unique=True,
            postgresql_where=text("source_url_hash IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"))
    storage_key: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    license: Mapped[str] = mapped_column(Text)
    attribution: Mapped[str] = mapped_column(Text)
    alt_text: Mapped[str] = mapped_column(Text)
    position: Mapped[int] = mapped_column(SmallInteger)
    # Remote ingestion provenance (SHOP-062); NULL for demo and referenced images.
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sha256: Mapped[str | None] = mapped_column(Text)
    source_url_hash: Mapped[str | None] = mapped_column(Text)
    # The page that states the author and the licence (SHOP-128).
    source_page_url: Mapped[str | None] = mapped_column(Text)
