"""Inventory module: stock levels and public availability categories (FR-CAT-010).

Public interface: `Availability`, `availability_of`, `availability_rows`,
`low_stock_report` (back office), `InsufficientStockError` and `InventoryService`
(including the order helpers `lock_and_check`, `decrement_for_order` and
`restock_for_order`, which run in the caller's transaction).
Exact stock counts never leave this module except through back-office use cases (M4).
"""

from app.modules.inventory.domain import Availability, availability_of
from app.modules.inventory.errors import InsufficientStockError
from app.modules.inventory.low_stock import LowStockReport, UrgentProduct, low_stock_report
from app.modules.inventory.queries import availability_rows
from app.modules.inventory.service import InventoryService

__all__ = [
    "Availability",
    "InsufficientStockError",
    "InventoryService",
    "LowStockReport",
    "UrgentProduct",
    "availability_of",
    "availability_rows",
    "low_stock_report",
]
