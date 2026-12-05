"""Profile and address API models (FR-PROF-001, FR-PROF-002). Requests forbid unknown fields;
the email and the password hash are never part of any request here."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.core.addresses import (
    OptionalText,
    PostalAddress,
    PostalCode,
    Text,
    normalize_country,
)

DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
OPTIONAL_FIELDS = frozenset({"line2", "region"})


class ProfileResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str
    display_name: str


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName


class AddressResponse(PostalAddress):
    id: int
    is_default: bool
    created_at: datetime


class AddressCreateRequest(PostalAddress):
    is_default: bool = Field(default=False, strict=True)


class AddressListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AddressResponse]


class AddressUpdateRequest(BaseModel):
    """Only the fields sent are changed; `line2` and `region` may be cleared with null."""

    model_config = ConfigDict(extra="forbid")

    full_name: Text | None = None
    line1: Text | None = None
    line2: OptionalText | None = None
    city: Text | None = None
    region: OptionalText | None = None
    postal_code: PostalCode | None = None
    country_code: str | None = None
    is_default: bool | None = Field(default=None, strict=True)

    @field_validator("country_code", mode="before")
    @classmethod
    def _known_country(cls, value: object) -> object:
        return None if value is None else normalize_country(value)

    @model_validator(mode="after")
    def _only_meaningful_changes(self) -> Self:
        sent = self.model_fields_set
        if not sent:
            raise ValueError("send at least one field")
        for name in sent - OPTIONAL_FIELDS:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self

    def changes(self) -> dict[str, str | None]:
        """The address fields that were sent (without the default flag)."""
        sent = self.model_dump(exclude_unset=True, exclude={"is_default"})
        return dict(sent)


__all__ = [
    "AddressCreateRequest",
    "AddressListResponse",
    "AddressResponse",
    "AddressUpdateRequest",
    "ProfileResponse",
    "ProfileUpdateRequest",
]
