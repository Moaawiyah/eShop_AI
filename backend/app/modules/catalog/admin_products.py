"""Product write use cases (SHOP-042, FR-ADM-003/004/005/014). Never commit: the admin use
case records the audit entry and commits, so the change and its audit row are atomic.

Status rules: draft -> active -> archived; archived -> draft or active (restore). Activation
needs a non-archived category, a positive price, one image and all required specifications.
There is no hard delete: products are archived (FR-ADM-014).

This file exceeds the ~150-line target: it is one cohesive use-case class (create, update and
status share validation and the specification and image replacement helpers).
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog import admin_product_views as views
from app.modules.catalog.admin_domain import (
    can_transition,
    validate_image_reference,
    validate_specifications,
)
from app.modules.catalog.admin_errors import (
    ActivationBlockedError,
    CategoryArchivedError,
    InvalidCatalogDataError,
    InvalidStatusTransitionError,
    SkuTakenError,
    SlugTakenError,
    VerifiedFactsError,
)
from app.modules.catalog.admin_repository import NOW, AdminCatalogRepository
from app.modules.catalog.admin_schemas import (
    ImageInput,
    ProductCreate,
    ProductStatusChange,
    ProductUpdate,
)
from app.modules.catalog.admin_support import (
    change,
    effective_schema,
    ensure_fresh,
    invalid_data,
    load_tree,
    search_text,
    short,
)
from app.modules.catalog.admin_views import AdminBrand, AdminProduct, AdminProductList, Written
from app.modules.catalog.demo_data import brand_slug
from app.modules.catalog.domain import (
    CatalogValidationError,
    ProductStatus,
    SpecValue,
    validate_prices,
    validate_sku,
    validate_slug,
)
from app.modules.catalog.errors import CategoryNotFoundError, ProductNotFoundError
from app.modules.catalog.models import Category, Product
from app.modules.catalog.price_changes import record_price_change
from app.modules.catalog.profile import SYNTHETIC_PROFILE, CatalogProfile
from app.modules.catalog.schemas import Image
from app.modules.inventory import InventoryService

ADMIN_SOURCE = "admin"


def _image_rows(
    product_id: int, images: list[ImageInput], hosts: Collection[str]
) -> list[dict[str, Any]]:
    rows = []
    for position, image in enumerate(images):
        with invalid_data():
            key = validate_image_reference(image.url, hosts)
        rows.append(
            {
                "product_id": product_id,
                "position": position,
                "storage_key": key,
                "source_url": key if key.startswith("https://") else None,
                "license": image.license,
                "attribution": image.attribution,
                "alt_text": image.alt_text,
            }
        )
    return rows


def _same_images(sent: list[ImageInput], current: list[Image]) -> bool:
    """An editor that sends the images back unchanged (ingested files included) edits nothing."""
    keys = ("url", "alt_text", "license", "attribution")
    return [[getattr(i, k) for k in keys] for i in sent] == [
        [getattr(i, k) for k in keys] for i in current
    ]


def _image_json(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [
        {
            "url": r["storage_key"],
            "alt_text": r["alt_text"],
            "attribution": r["attribution"],
            "license": r["license"],
        }
        for r in rows
    ]


# What a source backs in the `realworld` catalog; prices, slug and status are ours.
FACTS = frozenset({"name", "description", "brand", "category_id", "specifications", "images"})


class ProductAdministration:
    def __init__(
        self,
        session: AsyncSession,
        image_hosts: Collection[str] = (),
        profile: CatalogProfile = SYNTHETIC_PROFILE,
    ) -> None:
        self._profile = profile
        self._session = session
        self._repository = AdminCatalogRepository(session)
        self._hosts = frozenset(image_hosts)

    async def search(self, **filters: Any) -> AdminProductList:
        return await views.list_products(self._session, **filters)

    async def get(self, product_id: int) -> AdminProduct:
        return await views.get_product(self._session, product_id)

    async def brands(self) -> list[AdminBrand]:
        return await views.list_brands(self._session)

    async def _usable_category(self, category_id: int) -> Category:
        category = await self._repository.category(category_id, lock="share")
        if category is None:
            raise CategoryNotFoundError
        if category.archived_at is not None:
            raise CategoryArchivedError("The category is archived.")
        return category

    async def _spec_rows(
        self, product_id: int, category_id: int, values: dict[str, Any], *, require: bool
    ) -> tuple[dict[str, SpecValue], list[dict[str, Any]], Any]:
        tree = await load_tree(self._repository)
        schema = await effective_schema(self._repository, tree, category_id)
        with invalid_data():
            checked = validate_specifications(values, schema, require_all_required=require)
        ids = {a.key: a.id for a in schema}
        rows = [
            {
                "product_id": product_id,
                "attribute_id": ids[key],
                "value_numeric": v if not isinstance(v, bool | str) else None,
                "value_text": v if isinstance(v, str) else None,
                "value_bool": v if isinstance(v, bool) else None,
            }
            for key, v in checked.items()
        ]
        return checked, rows, schema

    async def create(self, payload: ProductCreate) -> Written[AdminProduct]:
        if self._profile.sources_required:
            raise VerifiedFactsError("Products of this catalog come from a verified import.")
        with invalid_data():
            slug, sku = validate_slug(payload.slug), validate_sku(payload.sku)
            validate_prices(payload.price_cents, payload.list_price_cents)
            brand_key = brand_slug(payload.brand)
        category = await self._usable_category(payload.category_id)
        if await self._repository.slug_taken(Product, slug, ignore=0):
            raise SlugTakenError("A product with this slug exists.")
        if await self._repository.sku_taken(sku):
            raise SkuTakenError("A product with this SKU exists.")
        brand = await self._repository.brand(brand_key, payload.brand)
        product = Product(
            sku=sku,
            slug=slug,
            category_id=category.id,
            brand_id=brand.id,
            name=payload.name,
            description=payload.description,
            price_cents=payload.price_cents,
            list_price_cents=payload.list_price_cents,
            status=ProductStatus.DRAFT.value,
            source=ADMIN_SOURCE,
            external_id=sku,
        )
        try:
            self._session.add(product)
            await self._session.flush()
        except IntegrityError:
            await self._session.rollback()
            raise SlugTakenError("The slug or SKU is already in use.") from None
        await InventoryService(self._session).ensure_stock_row(product.id)
        checked, spec_rows, schema = await self._spec_rows(
            product.id, category.id, dict(payload.specifications), require=False
        )
        image_rows = _image_rows(product.id, payload.images, self._hosts)
        product.search_text = search_text(product.name, brand.name, sku, None, schema, checked)
        await self._repository.replace_specs(product.id, spec_rows)
        await self._repository.replace_images(product.id, image_rows)
        await self._session.flush()
        await self._session.refresh(product)
        changes = {
            "sku": change(None, sku),
            "slug": change(None, slug),
            "name": change(None, product.name),
            "description": change(None, short(product.description)),
            "brand": change(None, brand.name),
            "category_id": change(None, category.id),
            "price_cents": change(None, product.price_cents),
            "list_price_cents": change(None, product.list_price_cents),
            "status": change(None, ProductStatus.DRAFT.value),
            "specifications": change(None, {k: views.to_json_value(v) for k, v in checked.items()}),
            "images": change(None, _image_json(image_rows)),
        }
        return Written(await views.detail(self._repository, product), changes)

    async def _locked(self, product_id: int, payload_version: Any) -> Product:
        product = await self._repository.product(product_id, lock=True)
        if product is None:
            raise ProductNotFoundError
        ensure_fresh(product.updated_at, payload_version)
        return product

    async def update(
        self, product_id: int, payload: ProductUpdate, *, actor_user_id: int
    ) -> Written[AdminProduct]:
        product = await self._locked(product_id, payload.updated_at)
        sent = payload.model_fields_set - {"updated_at"}
        current = await views.detail(self._repository, product)
        changes: dict[str, dict[str, Any]] = {}
        scalars = {
            f: getattr(payload, f)
            for f in ("slug", "name", "description", "price_cents", "list_price_cents")
            if f in sent and (getattr(payload, f) is not None or f == "list_price_cents")
        }
        with invalid_data():
            if "slug" in scalars:
                validate_slug(scalars["slug"])
            validate_prices(
                scalars.get("price_cents", product.price_cents),
                scalars.get("list_price_cents", product.list_price_cents),
            )
        new_slug = scalars.get("slug", product.slug)
        if new_slug != product.slug and await self._repository.slug_taken(
            Product, new_slug, ignore=product.id
        ):
            raise SlugTakenError("A product with this slug exists.")
        brand = await self._repository.brand_by_id(product.brand_id)
        brand_name = current.brand
        if payload.brand is not None and brand_slug_of(payload.brand) != brand.slug:
            brand = await self._repository.brand(brand_slug_of(payload.brand), payload.brand)
            brand_name = brand.name
        category_id = payload.category_id or product.category_id
        if category_id != product.category_id:
            await self._usable_category(category_id)
        active = product.status == ProductStatus.ACTIVE.value
        touched = payload.specifications is not None or category_id != product.category_id
        specs = (
            payload.specifications if payload.specifications is not None else current.specifications
        )
        schema = None
        checked: dict[str, SpecValue] = {}
        if touched:
            checked, spec_rows, schema = await self._spec_rows(
                product.id, category_id, dict(specs), require=active
            )
            after = {k: views.to_json_value(v) for k, v in checked.items()}
            if after != current.specifications or category_id != product.category_id:
                changes["specifications"] = change(current.specifications, after)
                await self._repository.replace_specs(product.id, spec_rows)
        if payload.images is not None and not _same_images(payload.images, current.images):
            rows = _image_rows(product.id, payload.images, self._hosts)
            if active and not rows and self._profile.active_needs_image:
                raise InvalidCatalogDataError("An active product needs at least one image.")
            before = [
                {
                    "url": i.url.lstrip("/") if not i.url.startswith("http") else i.url,
                    "alt_text": i.alt_text,
                    "attribution": i.attribution,
                    "license": i.license,
                }
                for i in current.images
            ]
            if before != _image_json(rows):
                changes["images"] = change(before, _image_json(rows))
                await self._repository.replace_images(product.id, rows)
        record_price_change(  # under the row lock, in the caller's transaction (AC-025)
            self._session,
            product.id,
            product.price_cents,
            scalars.get("price_cents", product.price_cents),
            source=ADMIN_SOURCE,
            actor_user_id=actor_user_id,
        )
        for field, value in scalars.items():
            old = getattr(product, field)
            if value != old:
                shown = short if field == "description" else (lambda x: x)
                changes[field] = change(
                    shown(old) if old is not None else None,
                    shown(value) if value is not None else None,
                )
                setattr(product, field, value)
        if brand.id != product.brand_id:
            changes["brand"] = change(current.brand, brand_name)
            product.brand_id = brand.id
        if category_id != product.category_id:
            changes["category_id"] = change(product.category_id, category_id)
            product.category_id = category_id
        if self._profile.sources_required and (locked := FACTS & changes.keys()):
            await self._session.rollback()
            raise VerifiedFactsError(f"Read-only in this catalog: {', '.join(sorted(locked))}.")
        if not changes:
            await self._session.rollback()  # no-op: nothing to write or audit
            return Written(current, {})
        if not self._profile.sources_required:  # verified facts, and so the text, are unchanged
            if schema is None:
                tree = await load_tree(self._repository)
                schema = await effective_schema(self._repository, tree, product.category_id)
                checked = await _current_values(self._repository, product.id)
            product.search_text = search_text(
                product.name, brand_name, product.sku, product.mpn, schema, checked
            )
        product.updated_at = NOW
        await self._session.flush()
        await self._session.refresh(product)
        return Written(await views.detail(self._repository, product), changes)

    async def change_status(
        self, product_id: int, payload: ProductStatusChange
    ) -> Written[AdminProduct]:
        product = await self._locked(product_id, payload.updated_at)
        current, target = ProductStatus(product.status), ProductStatus(payload.status)
        if current is target:
            return Written(await views.detail(self._repository, product), {})
        if not can_transition(current, target):
            raise InvalidStatusTransitionError(
                f"A {current.value} product cannot become {target.value}."
            )
        if target is ProductStatus.ACTIVE:
            await self._check_activation(product)
        product.status = target.value
        product.updated_at = NOW
        await self._session.flush()
        await self._session.refresh(product)
        changes = {"status": change(current.value, target.value)}
        return Written(await views.detail(self._repository, product), changes)

    async def _check_activation(self, product: Product) -> None:
        try:
            await self._usable_category(product.category_id)
        except CategoryArchivedError:
            raise ActivationBlockedError("The category is archived.") from None
        if product.price_cents <= 0:
            raise ActivationBlockedError("The price must be positive.")
        if self._profile.active_needs_image and not await self._repository.images(product.id):
            raise ActivationBlockedError("At least one image is required.")
        values = await _current_values(self._repository, product.id)
        tree = await load_tree(self._repository)
        schema = await effective_schema(self._repository, tree, product.category_id)
        try:
            validate_specifications(values, schema, require_all_required=True)
        except CatalogValidationError as error:
            raise ActivationBlockedError(str(error)) from None


def brand_slug_of(name: str) -> str:
    with invalid_data():
        return brand_slug(name)


async def _current_values(
    repository: AdminCatalogRepository, product_id: int
) -> dict[str, SpecValue]:
    return {key: value for key, (_, value) in (await repository.specs(product_id)).items()}
