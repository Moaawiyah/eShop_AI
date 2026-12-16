"""Audit actions and the registry of admin write routes (SHOP-041, AC-020, FR-ADM-010).

Every non-GET route under `/api/v1/admin` MUST be listed in `ADMIN_WRITE_AUDIT_ACTIONS` with the
action its handler records; `tests/api/test_admin_guards.py` fails the build for an
unmapped write route (and for a stale entry). Later tasks (catalog, inventory, orders and
customers admin) extend `AuditAction` and the registry together with their routes.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

ADMIN_PREFIX = "/api/v1/admin"
ROLE_PATH = f"{ADMIN_PREFIX}/users/{{user_id}}/roles/{{role}}"
ORDER_TRANSITION_PATH = f"{ADMIN_PREFIX}/orders/{{order_number}}/transitions"
CUSTOMER_DISABLE_PATH = f"{ADMIN_PREFIX}/customers/{{user_id}}/disable"
CUSTOMER_ENABLE_PATH = f"{ADMIN_PREFIX}/customers/{{user_id}}/enable"
INVENTORY_ADJUST_PATH = f"{ADMIN_PREFIX}/inventory/{{product_id}}/adjustments"
INVENTORY_THRESHOLD_PATH = f"{ADMIN_PREFIX}/inventory/{{product_id}}/low-stock-threshold"
PRODUCTS = f"{ADMIN_PREFIX}/products"
PRODUCT = f"{PRODUCTS}/{{product_id}}"
CATEGORIES = f"{ADMIN_PREFIX}/categories"
CATEGORY = f"{CATEGORIES}/{{category_id}}"
IMPORTS = f"{ADMIN_PREFIX}/imports"
IMPORT_DRY_RUN_PATH = f"{IMPORTS}/dry-runs"
IMPORT_RETRY_PATH = f"{IMPORTS}/{{import_id}}/retry"
IMPORT_RETRY_RECORDS_PATH = f"{IMPORTS}/{{import_id}}/retry-records"
IMPORT_DUPLICATE_DECISION_PATH = f"{IMPORTS}/{{import_id}}/duplicates/{{candidate_id}}/decision"
PRICE_SYNC = f"{ADMIN_PREFIX}/price-sync"
PRICE_SYNC_RUNS = f"{PRICE_SYNC}/runs"
PRICE_APPROVAL = f"{PRICE_SYNC}/approvals/{{approval_id}}"
JOBS = f"{ADMIN_PREFIX}/jobs"
JOB_RETRY_PATH = f"{JOBS}/{{job_id}}/retry"
JOB_DISCARD_PATH = f"{JOBS}/{{job_id}}/discard"


class AuditAction(StrEnum):
    ROLE_GRANT = "role.grant"
    ROLE_REVOKE = "role.revoke"
    INVENTORY_ADJUST = "inventory.adjust"
    INVENTORY_THRESHOLD_UPDATE = "inventory.threshold_update"
    USER_CREATE_ADMIN = "user.create_admin"  # recorded by the `create-admin` command
    ORDER_TRANSITION = "order.transition"
    CUSTOMER_DISABLE = "customer.disable"
    CUSTOMER_ENABLE = "customer.enable"
    PRODUCT_CREATE = "product.create"
    PRODUCT_UPDATE = "product.update"
    PRODUCT_STATUS_CHANGE = "product.status_change"
    CATEGORY_CREATE = "category.create"
    CATEGORY_UPDATE = "category.update"
    CATEGORY_MOVE = "category.move"
    CATEGORY_ARCHIVE = "category.archive"
    CATEGORY_RESTORE = "category.restore"
    CATEGORY_ATTRIBUTES_UPDATE = "category.attributes_update"
    IMPORT_REQUESTED = "import.requested"  # a file was uploaded and dry-run (SHOP-055)
    IMPORT_CONFIRMED = "import.confirmed"
    IMPORT_RETRIED = "import.retried"
    IMPORT_DUPLICATE_DECIDED = "import.duplicate_decided"  # probable duplicate review (SHOP-061)
    IMPORT_RECORDS_RETRIED = "import.records_retried"  # only failed and released rows (SHOP-061)
    PRICE_SYNC_REQUESTED = "price_sync.requested"  # "run now" (SHOP-059)
    PRICE_CHANGE_APPROVED = "price_change.approved"
    PRICE_CHANGE_REJECTED = "price_change.rejected"
    JOB_RETRIED = "job.retry"  # recorded by `JobQueue.retry` (the same string)
    JOB_DISCARDED = "job.discard"  # recorded by `JobQueue.discard`


# (HTTP method, declared path) -> the action recorded by a successful call.
ADMIN_WRITE_AUDIT_ACTIONS: Mapping[tuple[str, str], AuditAction] = {
    ("PUT", ROLE_PATH): AuditAction.ROLE_GRANT,
    ("DELETE", ROLE_PATH): AuditAction.ROLE_REVOKE,
    ("POST", ORDER_TRANSITION_PATH): AuditAction.ORDER_TRANSITION,
    ("POST", CUSTOMER_DISABLE_PATH): AuditAction.CUSTOMER_DISABLE,
    ("POST", CUSTOMER_ENABLE_PATH): AuditAction.CUSTOMER_ENABLE,
    ("POST", PRODUCTS): AuditAction.PRODUCT_CREATE,
    ("PATCH", PRODUCT): AuditAction.PRODUCT_UPDATE,
    ("POST", f"{PRODUCT}/status"): AuditAction.PRODUCT_STATUS_CHANGE,
    ("POST", CATEGORIES): AuditAction.CATEGORY_CREATE,
    ("PATCH", CATEGORY): AuditAction.CATEGORY_UPDATE,
    ("POST", f"{CATEGORY}/move"): AuditAction.CATEGORY_MOVE,
    ("POST", f"{CATEGORY}/archive"): AuditAction.CATEGORY_ARCHIVE,
    ("POST", f"{CATEGORY}/restore"): AuditAction.CATEGORY_RESTORE,
    ("PUT", f"{CATEGORY}/attributes"): AuditAction.CATEGORY_ATTRIBUTES_UPDATE,
    ("POST", INVENTORY_ADJUST_PATH): AuditAction.INVENTORY_ADJUST,
    ("PUT", INVENTORY_THRESHOLD_PATH): AuditAction.INVENTORY_THRESHOLD_UPDATE,
    ("POST", IMPORT_DRY_RUN_PATH): AuditAction.IMPORT_REQUESTED,
    ("POST", IMPORTS): AuditAction.IMPORT_CONFIRMED,
    ("POST", IMPORT_RETRY_PATH): AuditAction.IMPORT_RETRIED,
    ("POST", IMPORT_RETRY_RECORDS_PATH): AuditAction.IMPORT_RECORDS_RETRIED,
    ("POST", IMPORT_DUPLICATE_DECISION_PATH): AuditAction.IMPORT_DUPLICATE_DECIDED,
    ("POST", PRICE_SYNC_RUNS): AuditAction.PRICE_SYNC_REQUESTED,
    ("POST", f"{PRICE_APPROVAL}/approve"): AuditAction.PRICE_CHANGE_APPROVED,
    ("POST", f"{PRICE_APPROVAL}/reject"): AuditAction.PRICE_CHANGE_REJECTED,
    ("POST", JOB_RETRY_PATH): AuditAction.JOB_RETRIED,
    ("POST", JOB_DISCARD_PATH): AuditAction.JOB_DISCARDED,
}
