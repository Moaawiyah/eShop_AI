#!/usr/bin/env python3
"""Smoke test of a running local stack (SHOP-076): standard library only, synthetic data only.

    python3 scripts/smoke_stack.py --base http://127.0.0.1:3000 [--backend http://127.0.0.1:8000]

Checks, in order: backend readiness (when --backend is given), the storefront page, the catalog (needs the
demo data: `scripts/up.sh --seed`), registration and sign-in of a throwaway customer, add to cart, a
simulated checkout (`payment_outcome` approved, no card data) and one assistant turn (the stack must run
the mock provider; `scripts/up.sh` enables it). Everything goes through the frontend origin like a browser.
Exit code 0 only when every step passed. It creates one synthetic customer and one order per run.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def call(self, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None) -> tuple[int, Any]:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("Origin", self.base)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if method != "GET":
            request.add_header("X-CSRF-Token", self.csrf)
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        try:
            with self.opener.open(request, timeout=30) as response:
                raw, status = response.read(), response.status
        except urllib.error.HTTPError as error:
            raw, status = error.read(), error.code
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, raw.decode(errors="replace")

    def refresh_csrf(self) -> None:
        _, payload = self.call("GET", "/api/v1/auth/csrf")
        self.csrf = payload["csrf_token"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="http://127.0.0.1:3000", help="frontend origin")
    parser.add_argument("--backend", default="", help="backend origin for the readiness probe (optional)")
    parser.add_argument("--allow-remote", action="store_true",
                        help="allow hosts other than localhost (it creates a customer and an order)")
    args = parser.parse_args()
    for origin in (args.base, args.backend):
        host = urllib.parse.urlsplit(origin).hostname if origin else "localhost"
        if host not in LOCAL_HOSTS and not args.allow_remote:
            parser.error(f"refusing {host!r}: this test registers a customer and places an order; "
                         "use --allow-remote only for a stack you own")
    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(f"{'ok  ' if ok else 'FAIL'} {name}{(' - ' + detail) if detail and not ok else ''}")
        if not ok:
            failures.append(name)

    if args.backend:
        status, _ = Client(args.backend).call("GET", "/health/ready")
        check("backend /health/ready", status == 200, f"HTTP {status}")
    client = Client(args.base)
    status, page = client.call("GET", "/")
    check("storefront home page", status == 200 and "<html" in str(page), f"HTTP {status}")
    status, listing = client.call("GET", "/api/v1/products?page_size=50&availability=in_stock")
    items = listing["items"] if status == 200 and isinstance(listing, dict) else []
    check("catalog has demo data", len(items) > 0, "run scripts/up.sh --seed")
    if not items:
        return 1
    client.refresh_csrf()
    email, password = f"smoke-{secrets.token_hex(6)}@example.test", f"smoke {secrets.token_hex(12)} pass"
    status, _ = client.call("POST", "/api/v1/auth/register",
                            {"email": email, "display_name": "Smoke Test", "password": password})
    check("register (synthetic customer)", status == 202, f"HTTP {status}")
    status, _ = client.call("POST", "/api/v1/auth/sign-in", {"email": email, "password": password})
    check("sign in", status == 200, f"HTTP {status}")
    client.refresh_csrf()
    product = min(items, key=lambda item: item["price_cents"])
    status, _ = client.call("PUT", f"/api/v1/cart/items/{product['product_id']}", {"quantity": 1})
    check("add to cart", status == 200, f"HTTP {status}")
    status, cart = client.call("GET", "/api/v1/cart")
    options = (cart or {}).get("shipping_options", []) if status == 200 and isinstance(cart, dict) else []
    standard = next((o for o in options if o.get("method") == "standard"), None)
    check("cart shows a standard shipping option", standard is not None, f"HTTP {status}")
    if standard is not None:
        order = {
            "shipping_address": {"full_name": "Smoke Test", "line1": "1 Main St", "city": "Springfield",
                                 "postal_code": "12345", "country_code": "US"},
            "shipping_method": "standard", "payment_outcome": "approved",
            "expected_total_cents": standard["total_cents"],
        }
        status, placed = client.call("POST", "/api/v1/orders", order, {"Idempotency-Key": secrets.token_hex(16)})
        check("checkout (simulated payment)", status == 201 and placed.get("status") == "paid",
              f"HTTP {status} {placed if status >= 400 else ''}")
    status, answer = client.call("POST", "/api/v1/assistant/messages", {"message": "Show me headphones"})
    check("assistant answers (mock provider)", status == 200 and isinstance(answer, dict),
          f"HTTP {status}; the assistant needs FEATURE_AI_ASSISTANT=true")
    print("PASSED" if not failures else f"FAILED: {', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
