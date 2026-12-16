"""Mass-assignment guard (SHOP-040): every request body rejects unknown fields.

A client can therefore never smuggle `roles`, `permissions` or `is_active` into any endpoint
(profile, addresses, registration, checkout, cart, ...). Walks the OpenAPI document, so a new
endpoint with a lax body fails here.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.core.settings import Settings
from app.main import create_app

PRIVILEGED = {"roles", "role", "permissions", "is_active", "is_admin", "is_staff"}


def request_schemas(spec: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    found = []
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            body = operation.get("requestBody")
            if not body:
                continue
            schema = body["content"]["application/json"]["schema"]
            if "$ref" not in schema:  # a raw file upload (SHOP-055): bytes, no fields to assign
                assert schema == {"type": "string", "format": "binary"}, (method, path)
                continue
            name = schema["$ref"].rsplit("/", 1)[-1]
            found.append((method.upper(), path, spec["components"]["schemas"][name]))
    return found


def test_every_request_body_forbids_extra_fields(make_settings: Callable[..., Settings]) -> None:
    spec = create_app(make_settings(app_env="test")).openapi()
    schemas = request_schemas(spec)
    assert len(schemas) >= 8
    for method, path, schema in schemas:
        assert schema.get("additionalProperties") is False, (method, path)


def test_no_request_body_declares_a_privileged_field(
    make_settings: Callable[..., Settings],
) -> None:
    spec = create_app(make_settings(app_env="test")).openapi()
    for method, path, schema in request_schemas(spec):
        assert not PRIVILEGED & set(schema.get("properties", {})), (method, path)
