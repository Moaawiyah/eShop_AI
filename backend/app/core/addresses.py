"""Validated postal address shared by saved addresses and order snapshots (FR-CHK-002, FR-PROF-002).

Untrusted input is trimmed and bounded; the country must be an ISO 3166-1 alpha-2 code. No
verification against a real address service happens (synthetic data only).
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.core.countries import COUNTRY_CODES

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
OptionalText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
PostalCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=2, max_length=12, pattern=r"^[A-Za-z0-9 -]+$"
    ),
]


def normalize_country(value: Any) -> Any:
    """Upper-case a country code and reject unknown ones (`ValueError` becomes a 422)."""
    code = value.strip().upper() if isinstance(value, str) else value
    if code not in COUNTRY_CODES:
        raise ValueError("country_code must be an ISO 3166-1 alpha-2 code")
    return code


class PostalAddress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: Text
    line1: Text
    line2: OptionalText | None = None
    city: Text
    region: OptionalText | None = None
    postal_code: PostalCode
    country_code: str = Field(description="ISO 3166-1 alpha-2, e.g. US.")

    @field_validator("country_code", mode="before")
    @classmethod
    def _known_country(cls, value: Any) -> Any:
        return normalize_country(value)
