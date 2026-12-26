#!/usr/bin/env python3
"""Fresh-stack regression check for the home page (SHOP-083). Standard library only.

The frontend caches the category tree for 60 seconds, and any visit before the data is loaded
renders the home page with an empty catalog. On a NEW stack, give this script the command that loads
the data:

    python3 stack/check_fresh_catalog.py docker compose run --rm backend python -m app.seed demo

It needs the honest empty state first, keeps requesting the page while the command runs, so that
the frontend holds a recent empty answer, and then allows ONE request to show the catalog. There is
no retry after the load. The exit status is not zero when the page is wrong or the command fails.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request

NO_CATEGORIES, NO_PRODUCTS = "No categories yet.", "No products yet."


def problems(html: str, phase: str) -> list[str]:
    """What is wrong with the home page in this phase; empty when it is right."""
    main = html[html.find("<main") :]
    categories, products = main.count('href="/c/'), main.count('href="/p/')
    found = []
    if phase == "empty":
        if NO_CATEGORIES not in main or NO_PRODUCTS not in main:
            found.append("an empty catalog does not say so (is this a new stack?)")
        if categories or products:
            found.append("an empty catalog shows links")
    else:
        if NO_CATEGORIES in main or not categories:
            found.append("the first request after the data load shows no categories")
        if NO_PRODUCTS in main or not products:
            found.append("the first request after the data load shows no products")
    return found


def home_page(phase: str) -> bool:
    url = os.environ.get("BASE_URL", "http://127.0.0.1:3000")
    with urllib.request.urlopen(url, timeout=20) as response:  # noqa: S310 - loopback test stack
        found = problems(response.read().decode(), phase)
    for problem in found:
        print(f"FAIL {problem}", flush=True)
    if not found:
        print(f"ok   home page is right for a catalog that is {phase}", flush=True)
    return not found


def main() -> int:
    load = sys.argv[1:]
    if not load:
        sys.exit("usage: check_fresh_catalog.py <command that loads the demo data>")
    if not home_page("empty"):
        return 1
    with subprocess.Popen(load) as loading:
        while loading.poll() is None:  # visitors during the load: the cached answer stays recent
            with urllib.request.urlopen(os.environ.get("BASE_URL", "http://127.0.0.1:3000"), timeout=20):  # noqa: S310
                pass
            time.sleep(0.25)
    if loading.returncode != 0:
        print("FAIL the data load failed")
        return loading.returncode
    return 0 if home_page("filled") else 1


if __name__ == "__main__":
    sys.exit(main())
