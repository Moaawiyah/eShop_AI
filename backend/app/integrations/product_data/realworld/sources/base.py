"""Shared JSON fetch of the open-data adapters: one place for status, type and shape checks."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.integrations.errors import InvalidResponse
from app.integrations.http.client import HttpClient


class JsonSource:
    """Subclasses set `name`, the Gatekeeper provider they are charged to."""

    name: str

    def __init__(self, http: HttpClient, *, user_agent: str | None = None) -> None:
        self._http = http
        self._headers = {"Accept": "application/json"}
        if user_agent:  # Wikimedia requires a contact (see docs/integrations)
            self._headers["User-Agent"] = user_agent

    async def _json(self, operation: str, url: str, params: Mapping[str, str]) -> Any:
        response = await self._http.request(
            self.name, operation, "GET", url, params=params, headers=self._headers
        )
        if "json" not in response.headers.get("content-type", "").lower():
            raise self._invalid("unexpected content type", operation)
        try:
            return json.loads(response.body)
        except (ValueError, RecursionError):
            raise self._invalid("malformed JSON", operation) from None

    def _invalid(self, message: str, operation: str) -> InvalidResponse:
        return InvalidResponse(message, provider=self.name, operation=operation)
