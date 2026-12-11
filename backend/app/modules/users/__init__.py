"""Users module: accounts, profile, saved addresses and back-office roles.

Public interface: `UsersService` (its `roles` is a `UserRoles`), `UserAccount`, `UserAccess`,
`StaffMember`, `normalize_email`, `AddressBook` and `SavedAddress`. ORM models and the
repository are private (ARCHITECTURE 3.4).
"""

from app.modules.users.addresses import AddressBook, SavedAddress
from app.modules.users.emails import normalize_email
from app.modules.users.roles import StaffMember, UserAccess, UserRoles
from app.modules.users.service import UserAccount, UsersService

__all__ = [
    "AddressBook",
    "SavedAddress",
    "StaffMember",
    "UserAccess",
    "UserAccount",
    "UserRoles",
    "UsersService",
    "normalize_email",
]
