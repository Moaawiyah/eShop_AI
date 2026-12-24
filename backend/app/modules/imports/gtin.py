"""GTIN validation for the import (the rule lives with the product-data port; SHOP-128)."""

from app.integrations.product_data.gtin import GTIN_LENGTHS, gtin_check_digit, is_valid_gtin

__all__ = ["GTIN_LENGTHS", "gtin_check_digit", "is_valid_gtin"]
