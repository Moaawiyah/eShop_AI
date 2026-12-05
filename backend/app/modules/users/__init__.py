"""Users module: accounts and (later) profiles, addresses and roles.

Public interface: `UsersService`, `UserAccount` and `normalize_email`. ORM
models and the repository are private (ARCHITECTURE 3.4).
"""

from app.modules.users.emails import normalize_email
from app.modules.users.service import UserAccount, UsersService

__all__ = ["UserAccount", "UsersService", "normalize_email"]
