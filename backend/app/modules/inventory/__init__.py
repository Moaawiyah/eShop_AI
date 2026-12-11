"""Inventory module: stock levels and public availability categories (FR-CAT-010).

Public interface: `Availability`, `availability_of`, `availability_rows`,
`InsufficientStockError` and `InventoryService` (including the order helpers `lock_and_check`,
`decrement_for_order` and `restock_for_order`, which run in the caller's transaction).
Exact stock counts leave this module only through `StockAdministration` (back office, SHOP-043).
"""

from app.modules.inventory.administration import (
    Movement,
    MovementFilter,
    StockAdministration,
    StockLevel,
)
from app.modules.inventory.domain import (
    MAX_ADJUSTMENT,
    MAX_LOW_STOCK_THRESHOLD,
    MAX_NOTE_LENGTH,
    AdjustmentReason,
    Availability,
    availability_of,
)
from app.modules.inventory.errors import InsufficientStockError
from app.modules.inventory.queries import availability_rows
from app.modules.inventory.service import InventoryService

__all__ = [
    "MAX_ADJUSTMENT",
    "MAX_LOW_STOCK_THRESHOLD",
    "MAX_NOTE_LENGTH",
    "AdjustmentReason",
    "Availability",
    "InsufficientStockError",
    "InventoryService",
    "Movement",
    "MovementFilter",
    "StockAdministration",
    "StockLevel",
    "availability_of",
    "availability_rows",
]
