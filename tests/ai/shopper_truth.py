"""Expected products of a shopper label: plain SQL on the label's fields against the seeded
catalog. It never calls application filters, search or ranking."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import Engine, text

from shopper_data import Label, SpecNeed

OPERATORS = {"eq": "=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
IN_CATEGORY = """p.category_id IN (
    WITH RECURSIVE tree AS (
        SELECT id FROM categories WHERE slug = :category
        UNION ALL SELECT c.id FROM categories c JOIN tree t ON c.parent_id = t.id
    ) SELECT id FROM tree)"""

Verdicts = dict[str, dict[str, bool]]  # active product slug -> requirement -> met


def spec_sql(index: int, need: SpecNeed) -> str:
    value = need.value
    kind = "bool" if isinstance(value, bool) else "text" if isinstance(value, str) else "numeric"
    column = f"s.value_{kind}"
    test = (
        f"starts_with({column}, :value{index})"
        if need.op == "prefix"
        else f"{column} {OPERATORS[need.op]} :value{index}"
    )
    return f"EXISTS (SELECT 1 FROM product_specs s JOIN category_attributes a ON a.id = s.attribute_id WHERE s.product_id = p.id AND a.key = :key{index} AND {test})"  # noqa: S608  # only fixed fragments; label values are bound


def requirements(label: Label) -> tuple[dict[str, str], dict[str, Any]]:
    """Requirement name -> SQL condition, and the bound parameters."""
    sql: dict[str, str] = {}
    params: dict[str, Any] = {}
    if label.category:
        sql["category"], params["category"] = IN_CATEGORY, label.category
    if label.budget and label.budget.max_cents is not None:
        sql["budget max"], params["high"] = "p.price_cents <= :high", label.budget.max_cents
    if label.budget and label.budget.min_cents is not None:
        sql["budget min"], params["low"] = "p.price_cents >= :low", label.budget.min_cents
    if label.brands_include:
        sql["brand include"], params["include"] = "b.name = ANY(:include)", label.brands_include
    if label.brands_exclude:
        sql["brand exclude"], params["exclude"] = "b.name <> ALL(:exclude)", label.brands_exclude
    for i, need in enumerate(label.specs):
        sql[f"spec {need.key} {need.op} {need.value}"] = spec_sql(i, need)
        params |= {f"key{i}": need.key, f"value{i}": need.value}
    return sql, params


def verdicts(engine: Engine, label: Label) -> Verdicts:
    """For every active product, which requirements of the label it meets."""
    sql, params = requirements(label)
    columns = "".join(f", {condition} AS r{i}" for i, condition in enumerate(sql.values()))
    query = f"SELECT p.slug{columns} FROM products p JOIN brands b ON b.id = p.brand_id WHERE p.status = 'active'"  # noqa: S608  # only fixed fragments; label values are bound
    with engine.connect() as conn:
        rows = conn.execute(text(query), params).all()
    return {row[0]: dict(zip(sql, map(bool, row[1:]), strict=True)) for row in rows}


def expected_products(found: Verdicts, ignoring: Iterable[str] = ()) -> set[str]:
    skip = set(ignoring)
    return {slug for slug, met in found.items() if all(ok for n, ok in met.items() if n not in skip)}  # fmt: skip
