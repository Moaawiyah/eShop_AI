"""What the catalog says about the attributes of a category (public schema data)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class AttributeInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    name: str
    data_type: str
    unit: str | None = None
    filterable: bool = True  # False: the catalog cannot filter on it; checked in code on specs
    values: tuple[str, ...] = ()  # the values of a text attribute that products actually have
