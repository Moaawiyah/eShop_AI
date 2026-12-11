"""Back-office role assignments (SHOP-040, ARCHITECTURE 7). Private to the users module.

A user without rows here is a customer. The CHECK lists the roles defined in
`app.core.permissions.Role`; adding a role needs a migration that extends it.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.permissions import Role
from app.database.base import Base

ROLE_VALUES = ", ".join(f"'{role.value}'" for role in Role)


class UserRoleRow(Base):
    __tablename__ = "user_roles"
    __table_args__ = (
        CheckConstraint(f"role IN ({ROLE_VALUES})", name="known_role"),
        Index("ix_user_roles_role", "role"),
    )

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(Text, primary_key=True)
    granted_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
