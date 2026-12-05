"""Users module: accounts, profile and saved addresses (roles follow in M4).

Public interface: `UsersService`, `UserAccount`, `normalize_email`, `AddressBook` and
`SavedAddress`. ORM models and the repository are private (ARCHITECTURE 3.4).
"""

from app.modules.users.addresses import AddressBook, SavedAddress
from app.modules.users.emails import normalize_email
from app.modules.users.service import UserAccount, UsersService

__all__ = ["AddressBook", "SavedAddress", "UserAccount", "UsersService", "normalize_email"]
