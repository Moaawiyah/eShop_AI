"""Deterministic canary values for the log leakage scan tests (SHOP-082; AC-036).

The values are derived at run time from a label, so the repository holds no secret-looking literal
for Gitleaks to flag, yet every run uses the same canaries (deterministic tests).
"""

from __future__ import annotations

import hashlib


def canary_hex(label: str, length: int = 24) -> str:
    """A stable hex string of `length` characters derived from `label`."""
    digest = hashlib.sha256(f"eshop-log-leak-canary:{label}".encode()).hexdigest()
    while len(digest) < length:
        digest += hashlib.sha256(digest.encode()).hexdigest()
    return digest[:length]


def canary(label: str, prefix: str = "cnry") -> str:
    """A distinctive canary such as `cnry-session-<24 hex>`, unique per label."""
    return f"{prefix}-{label}-{canary_hex(label)}"
