"""Address book use cases (FR-PROF-002): the public interface for saved addresses.

Every method takes the owner's `user_id` and only ever touches that user's rows, so another
customer's address is simply "not found". Mutations lock the user row first, which
serializes concurrent changes of one customer's address book (limit and default rules). The
service commits its own writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.addresses import PostalAddress
from app.modules.users.address_models import MAX_ADDRESSES, Address
from app.modules.users.errors import AddressLimitError, AddressNotFoundError
from app.modules.users.models import User


@dataclass(frozen=True, slots=True)
class SavedAddress:
    id: int
    address: PostalAddress
    is_default: bool
    created_at: datetime


def _saved(row: Address) -> SavedAddress:
    address = PostalAddress(
        full_name=row.full_name,
        line1=row.line1,
        line2=row.line2,
        city=row.city,
        region=row.region,
        postal_code=row.postal_code,
        country_code=row.country_code,
    )
    return SavedAddress(row.id, address, row.is_default, row.created_at)


class AddressBook:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def for_user(self, user_id: int) -> list[SavedAddress]:
        query = select(Address).where(Address.user_id == user_id).order_by(Address.id)
        return [_saved(row) for row in await self._session.scalars(query)]

    async def get(self, user_id: int, address_id: int) -> SavedAddress | None:
        row = await self._row(user_id, address_id)
        return _saved(row) if row else None

    async def create(
        self, user_id: int, address: PostalAddress, *, is_default: bool
    ) -> SavedAddress:
        await self._lock_user(user_id)
        existing = (
            await self._session.scalars(select(Address.id).where(Address.user_id == user_id))
        ).all()
        if len(existing) >= MAX_ADDRESSES:
            raise AddressLimitError(MAX_ADDRESSES)
        make_default = is_default or not existing  # the first address is the default
        if make_default:
            await self._clear_default(user_id)
        row = Address(user_id=user_id, is_default=make_default, **address.model_dump())
        self._session.add(row)
        await self._session.commit()
        return _saved(row)

    async def update(
        self, user_id: int, address_id: int, changes: dict[str, Any], *, is_default: bool | None
    ) -> SavedAddress:
        """Apply the given fields (validated again as a whole) and optionally the default flag."""
        await self._lock_user(user_id)
        row = await self._row(user_id, address_id)
        if row is None:
            raise AddressNotFoundError
        merged = PostalAddress.model_validate({**_saved(row).address.model_dump(), **changes})
        if is_default:
            await self._clear_default(user_id)
        for field, value in merged.model_dump().items():
            setattr(row, field, value)
        if is_default is not None:
            row.is_default = is_default
        await self._session.commit()
        return _saved(row)

    async def delete(self, user_id: int, address_id: int) -> None:
        """Delete an address; when it was the default, the newest remaining one takes over."""
        await self._lock_user(user_id)
        row = await self._row(user_id, address_id)
        if row is None:
            raise AddressNotFoundError
        was_default = row.is_default
        await self._session.execute(delete(Address).where(Address.id == row.id))
        if was_default:
            newest = (
                await self._session.scalars(
                    select(Address)
                    .where(Address.user_id == user_id)
                    .order_by(Address.id.desc())
                    .limit(1)
                )
            ).first()
            if newest is not None:
                newest.is_default = True
        await self._session.commit()

    async def _row(self, user_id: int, address_id: int) -> Address | None:
        query = select(Address).where(Address.id == address_id, Address.user_id == user_id)
        return (await self._session.scalars(query)).one_or_none()

    async def _lock_user(self, user_id: int) -> None:
        await self._session.execute(select(User.id).where(User.id == user_id).with_for_update())

    async def _clear_default(self, user_id: int) -> None:
        await self._session.execute(
            update(Address)
            .where(Address.user_id == user_id, Address.is_default)
            .values(is_default=False)
        )
