"""Inventory module: stock levels and public availability categories (FR-CAT-010).

Public interface: `Availability`, `availability_of`, `availability_rows` and
`InventoryService`. Exact stock counts never leave this module except
through back-office use cases (M4).
"""

from app.modules.inventory.domain import Availability, availability_of
from app.modules.inventory.queries import availability_rows
from app.modules.inventory.service import InventoryService

__all__ = ["Availability", "InventoryService", "availability_of", "availability_rows"]
