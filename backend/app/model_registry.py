"""Imports every module's ORM models so `Base.metadata` knows all tables.

Used by Alembic (`migrations/env.py`) and the integration tests. Composition
level, like `bootstrap.py`; add each new module's models here.
"""

from __future__ import annotations

from app.database.base import Base
from app.modules.auth import mfa_models, password_reset_models
from app.modules.cart import models as cart_models
from app.modules.catalog import models as catalog_models
from app.modules.imports import models as imports_models
from app.modules.imports import price_models as price_sync_models
from app.modules.inventory import models as inventory_models
from app.modules.orders import models as orders_models
from app.modules.payments import models as payments_models
from app.modules.users import models as users_models
from app.modules.users import role_models as user_role_models
from app.platform.audit import models as audit_models
from app.platform.jobs import models as jobs_models
from app.platform.notifications import models as notification_models

MODEL_MODULES = (
    audit_models,
    cart_models,
    jobs_models,
    mfa_models,
    notification_models,
    password_reset_models,
    catalog_models,
    imports_models,
    price_sync_models,
    inventory_models,
    orders_models,
    payments_models,
    users_models,
    user_role_models,
)
metadata = Base.metadata
