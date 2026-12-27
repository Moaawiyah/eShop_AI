"""Inventory administration use cases (SHOP-043); the transaction boundary is here.

An adjustment or threshold change writes stock, movement and its audit entry in ONE transaction
(audit before commit); refusals record nothing. Products come from the public catalog lookup and
actors from the public users service.
"""

from __future__ import annotations

from math import ceil

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.telemetry import metrics
from app.core.telemetry.catalog import INVENTORY_ADJUSTMENTS
from app.modules.admin.audit_actions import AuditAction
from app.modules.admin.errors import TargetNotFoundError
from app.modules.admin.inventory_schemas import (
    AdjustmentRequest,
    AdjustmentResponse,
    MovementActor,
    MovementListResponse,
    MovementResponse,
    ProductRef,
    StockItemResponse,
    StockListResponse,
)
from app.modules.admin.schemas import AdminPagination
from app.modules.auth.authorization import Actor
from app.modules.catalog import CatalogLookup, ProductInfo
from app.modules.inventory import (
    Availability,
    Movement,
    MovementFilter,
    StockAdministration,
    StockLevel,
)
from app.modules.users import UserAccount, UsersService
from app.platform import audit

ATTENTION = (Availability.LOW_STOCK, Availability.OUT_OF_STOCK)


class InventoryAdministration:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._stock = StockAdministration(session)
        self._catalog = CatalogLookup(session)
        self._users = UsersService(session)

    async def overview(
        self,
        *,
        search: str | None,
        statuses: tuple[Availability, ...] | None,
        page: int,
        page_size: int,
    ) -> StockListResponse:
        ids = await self._catalog.search_ids(search) if search else None
        levels, total = await self._stock.overview(
            product_ids=ids, statuses=statuses, limit=page_size, offset=(page - 1) * page_size
        )
        items = await self._items(levels)
        return StockListResponse(items=items, pagination=_pagination(page, page_size, total))

    async def movements(
        self, filters: MovementFilter, page: int, page_size: int
    ) -> MovementListResponse:
        moves, total = await self._stock.movements(
            filters, limit=page_size, offset=(page - 1) * page_size
        )
        items = await self._moves(moves)
        return MovementListResponse(items=items, pagination=_pagination(page, page_size, total))

    async def adjust(
        self, actor: Actor, product_id: int, body: AdjustmentRequest
    ) -> AdjustmentResponse:
        await self._require_product(product_id)
        before, after, movement = await self._stock.adjust(
            product_id, body.delta, body.reason, body.note, actor.user_id
        )
        changes: audit.ChangeSet = {
            "on_hand": {"before": before, "after": after},
            "reason": {"before": None, "after": body.reason.value},
        }
        await self._record(actor, AuditAction.INVENTORY_ADJUST, product_id, changes)
        await self._session.commit()
        metrics.count(INVENTORY_ADJUSTMENTS, reason=body.reason.value)
        return AdjustmentResponse(
            item=await self._item(product_id), movement=(await self._moves([movement]))[0]
        )

    async def set_threshold(self, actor: Actor, product_id: int, value: int) -> StockItemResponse:
        """Unchanged values are a no-op: nothing is written and no audit entry recorded."""
        await self._require_product(product_id)
        before, after = await self._stock.set_threshold(product_id, value)
        if before != after:
            changes = {"low_stock_threshold": {"before": before, "after": after}}
            await self._record(actor, AuditAction.INVENTORY_THRESHOLD_UPDATE, product_id, changes)
        await self._session.commit()
        return await self._item(product_id)

    async def _require_product(self, product_id: int) -> None:
        if product_id not in await self._catalog.by_ids([product_id]):
            raise TargetNotFoundError

    async def _record(
        self, actor: Actor, action: AuditAction, product_id: int, changes: audit.ChangeSet
    ) -> None:
        await audit.record(
            self._session,
            audit.AuditActor.user(actor.user_id),
            action,
            "inventory_item",
            product_id,
            changes,
        )

    async def _item(self, product_id: int) -> StockItemResponse:
        level = await self._stock.level(product_id)
        if level is None:  # cannot happen: the row was written in this request
            raise TargetNotFoundError
        return (await self._items([level]))[0]

    async def _items(self, levels: list[StockLevel]) -> list[StockItemResponse]:
        products = await self._catalog.by_ids(level.product_id for level in levels)
        return [
            StockItemResponse(
                product=_ref(level.product_id, products),
                on_hand=level.on_hand,
                low_stock_threshold=level.low_stock_threshold,
                status=level.availability,
                last_movement_at=level.last_movement_at,
            )
            for level in levels
        ]

    async def _moves(self, moves: list[Movement]) -> list[MovementResponse]:
        products = await self._catalog.by_ids({m.product_id for m in moves})
        actors = await self._users.get_many({m.actor_id for m in moves if m.actor_id})
        return [_move(m, products, actors) for m in moves]


def _ref(product_id: int, products: dict[int, ProductInfo]) -> ProductRef:
    info = products.get(product_id)
    return ProductRef(
        id=product_id, sku=info.sku if info else None, name=info.name if info else None
    )


def _actor(user: UserAccount) -> MovementActor:
    return MovementActor(id=user.id, email=user.email, display_name=user.display_name)


def _move(
    move: Movement, products: dict[int, ProductInfo], actors: dict[int, UserAccount]
) -> MovementResponse:
    return MovementResponse(
        id=move.id,
        product=_ref(move.product_id, products),
        delta=move.delta,
        reason=move.reason,
        adjustment_reason=move.adjustment_reason,
        note=move.note,
        actor=_actor(actors[move.actor_id]) if move.actor_id else None,
        order_id=move.order_id,
        created_at=move.created_at,
    )


def _pagination(page: int, page_size: int, total: int) -> AdminPagination:
    return AdminPagination(
        page=page, page_size=page_size, total_items=total, total_pages=ceil(total / page_size)
    )
