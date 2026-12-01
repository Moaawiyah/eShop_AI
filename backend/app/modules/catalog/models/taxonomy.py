"""Brands, the category tree and per-category attribute schemas (FR-CAT-002 to 004).

Category slugs are unique across the whole tree (stricter than per parent),
so public category URLs need a single slug. Attributes are inherited: a
product's schema is its category's attributes plus those of its ancestors.
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    SmallInteger,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base

IDENTITY = Identity(always=True)


class Brand(Base):
    __tablename__ = "brands"
    __table_args__ = (CheckConstraint("slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="slug_format"),)

    id: Mapped[int] = mapped_column(BigInteger, IDENTITY, primary_key=True)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        CheckConstraint("slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="slug_format"),
        CheckConstraint("depth BETWEEN 0 AND 3", name="depth_range"),
        CheckConstraint("(parent_id IS NULL) = (depth = 0)", name="root_depth"),
    )

    id: Mapped[int] = mapped_column(BigInteger, IDENTITY, primary_key=True)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), index=True
    )
    slug: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    depth: Mapped[int] = mapped_column(SmallInteger)
    sort_order: Mapped[int] = mapped_column(SmallInteger, server_default="0")


class CategoryAttribute(Base):
    __tablename__ = "category_attributes"
    __table_args__ = (
        CheckConstraint("data_type IN ('numeric', 'text', 'boolean')", name="data_type_allowed"),
        CheckConstraint("key ~ '^[a-z][a-z0-9_]{0,39}$'", name="key_format"),
        # Leading column also serves the category_id foreign key.
        UniqueConstraint("category_id", "key"),
    )

    id: Mapped[int] = mapped_column(BigInteger, IDENTITY, primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"))
    key: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    data_type: Mapped[str] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(Text)
    filterable: Mapped[bool]
    comparable: Mapped[bool]
    sort_order: Mapped[int] = mapped_column(SmallInteger, server_default="0")
