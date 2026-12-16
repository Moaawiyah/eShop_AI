"""Base class of HTTP product sources (SHOP-058, FR-IMP-017 to 019, FR-PLAT-004).

Every request goes through the shared `HttpClient`, so the SSRF guard, the Gatekeeper
(flag, provider switch, quota, concurrency) and bounded retries apply; the adapter never
opens a socket. Per page: cache hit -> no request and no quota charge; miss -> one logical
call, strict validation, then the validated page is cached. A `RateLimited` error keeps a
bounded `retry_after` so the job runner can back off; policy denials propagate unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar

from pydantic import BaseModel, ValidationError

from app.integrations.errors import InvalidResponse, RateLimited, ResponseTooLarge
from app.integrations.http.client import HttpClient, HttpResponse
from app.integrations.product_data import parsing
from app.integrations.product_data.external.cache import ResponseCache
from app.integrations.product_data.external.models import PricePage, ProductPage
from app.integrations.product_data.models import ParsedFile, PriceRecord, ProductRecord


class HttpProductSource:
    """Subclasses set `name` (the Gatekeeper provider name) and, if needed, the paths."""

    name: str
    products_path: ClassVar[str] = "/v1/products"
    prices_path: ClassVar[str] = "/v1/prices"

    def __init__(
        self,
        *,
        http: HttpClient,
        cache: ResponseCache,
        base_url: str,
        max_response_bytes: int = 1_048_576,
        max_pages: int = 20,
        max_retry_after_seconds: float = 300.0,
    ) -> None:
        self._http, self._cache = http, cache
        self._base_url = base_url.rstrip("/")
        self._max_bytes, self._max_pages = max_response_bytes, max_pages
        self._max_retry_after = max_retry_after_seconds

    async def fetch_products(self) -> Sequence[ProductRecord]:
        pages = await self._pages("fetch_products", self.products_path, ProductPage)
        records = [item.to_record() for page in pages for item in page.items]
        self._require_unique([r.external_id for r in records], "fetch_products")
        return records

    async def fetch_prices(self) -> Sequence[PriceRecord]:
        pages = await self._pages("fetch_prices", self.prices_path, PricePage)
        records = [item.to_record() for page in pages for item in page.items]
        self._require_unique([r.external_id for r in records], "fetch_prices")
        return records

    def parse_file(self, filename: str, content: bytes) -> ParsedFile:
        return parsing.parse_file(filename, content)

    async def _pages[P: ProductPage | PricePage](
        self, operation: str, path: str, model: type[P]
    ) -> list[P]:
        pages: list[P] = []
        seen: set[str] = set()
        cursor: str | None = None
        while True:
            if len(pages) >= self._max_pages:
                raise self._invalid("too many pages", operation)
            page = await self._page(operation, path, model, cursor)
            pages.append(page)
            cursor = page.next_cursor
            if cursor is None:
                return pages
            if cursor in seen:
                raise self._invalid("pagination cursor repeated", operation)
            seen.add(cursor)

    async def _page[P: BaseModel](
        self, operation: str, path: str, model: type[P], cursor: str | None
    ) -> P:
        key = f"{operation}:{cursor or ''}"
        cached = await self._cache.get(self.name, key)
        if cached is not None:
            try:
                return model.model_validate_json(cached, strict=True)
            except ValidationError:  # a corrupt entry is a miss, never an error
                pass
        params = {"cursor": cursor} if cursor else None
        try:
            response = await self._http.request(
                self.name,
                operation,
                "GET",
                self._base_url + path,
                params=params,
                headers={"Accept": "application/json"},
            )
        except RateLimited as error:
            if error.retry_after is not None:
                error.retry_after = min(error.retry_after, self._max_retry_after)
            raise
        page = self._parse(response, model, operation)
        await self._cache.set(self.name, key, page.model_dump_json().encode())
        return page

    def _parse[P: BaseModel](self, response: HttpResponse, model: type[P], operation: str) -> P:
        if response.status != 200:
            raise self._invalid("unexpected status", operation)
        if not response.headers.get("content-type", "").lower().startswith("application/json"):
            raise self._invalid("unexpected content type", operation)
        if len(response.body) > self._max_bytes:
            raise ResponseTooLarge(
                "response exceeds the source size cap", provider=self.name, operation=operation
            )
        try:
            return model.model_validate_json(response.body, strict=True)
        except ValidationError:  # content is never echoed
            raise self._invalid("response failed validation", operation) from None

    def _require_unique(self, ids: list[str], operation: str) -> None:
        if len(set(ids)) != len(ids):
            raise self._invalid("duplicate external ids", operation)

    def _invalid(self, message: str, operation: str) -> InvalidResponse:
        return InvalidResponse(message, provider=self.name, operation=operation)
