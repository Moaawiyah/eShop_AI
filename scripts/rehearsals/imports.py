"""A real product import that is interrupted, and one that fails and is repeated by a member of staff. Afterwards every row of
the file is one product, whatever happened in between."""

from __future__ import annotations

import secrets
from typing import Any

from cluster_proofs.browser import Browser
from cluster_proofs.core import Report, Target, wait_until
from cluster_proofs.rotation import staff_sign_in

from .books import Books

ROWS = 5000  # about 16 s at the measured 18,700 rows a minute: time enough to interrupt it
PATH = "/api/v1/admin/imports"
STATE = """select json_build_object('status', (select status from import_jobs where id = {id}),
    'products', (select count(*) from products where source = '{source}'),
    'names', (select count(distinct external_id) from products where source = '{source}'),
    'history', (select count(*) from price_history h join products p on p.id = h.product_id where p.source = '{source}'))"""


def rows(source: str, count: int) -> list[dict[str, Any]]:
    """Random names, because similar ones would be held for review as probable duplicates. A brand of its own: each new row is compared
    with all products of its brand and category from other sources, so a second file of the same brand takes over 40 s to check, and
    the storefront gives up after 10 s (HTTP 502, found on 2026-12-28)."""
    return [{"external_id": f"{source}-{number}", "name": f"Proof {secrets.token_hex(12)}", "brand": f"Brand {source}",
             "category": "laptops-computers", "price_cents": 10_000 + number} for number in range(count)]  # fmt: skip


def problems(state: dict[str, Any], count: int) -> list[str]:
    wanted = {"status": "succeeded", "products": count, "names": count, "history": 0}
    return [f"{name} {state.get(name)}, not {value}" for name, value in wanted.items() if state.get(name) != value]


class Import:
    """Uploaded, checked and confirmed through the back office, and already writing products."""

    def __init__(self, target: Target, books: Books, staff: tuple[str, str]) -> None:
        self.target, self.books, self.staff = target, books, staff
        self.source = f"proof-{secrets.token_hex(4)}"
        browser = self.office()
        upload = self.post(browser, f"/dry-runs?filename=proof.json&source={self.source}", rows(self.source, ROWS), 201)
        if upload["summary"]["valid_rows"] != ROWS:
            raise RuntimeError(f"the file has only {upload['summary']['valid_rows']} valid rows")
        self.id = int(self.post(browser, "", {"upload_id": upload["upload_id"]}, 202)["id"])
        if not wait_until(lambda: 0 < self.state()["products"] < ROWS, 60, 0.2):
            raise RuntimeError(f"the import was not caught at work: {self.state()}")

    def office(self) -> Browser:
        browser = Browser(self.target)
        if (status := staff_sign_in(self.target, *self.staff, browser=browser)) != 200:
            raise RuntimeError(f"staff cannot sign in: HTTP {status}")
        return browser

    @staticmethod
    def post(browser: Browser, path: str, body: Any, wanted: int) -> dict[str, Any]:
        browser.refresh()
        status, answer, _ = browser.call("POST", PATH + path, body)
        if status != wanted or not isinstance(answer, dict):
            raise RuntimeError(f"POST {PATH}{path.split('?')[0]}: HTTP {status}")
        return answer

    def state(self) -> dict[str, Any]:
        found: dict[str, Any] = self.books.read(STATE.format(id=self.id, source=self.source))
        return found

    def repeat(self) -> None:
        """What the runbook tells staff to do with a failed import, once its cause is gone."""
        self.id = int(self.post(self.office(), f"/{self.id}/retry", None, 202)["id"])

    def prove(self, report: Report, proof: str, seconds: float) -> None:
        done = wait_until(lambda: self.state()["status"] in ("succeeded", "partially_succeeded", "failed"), seconds, 1)
        found = problems(self.state(), ROWS)
        report.add(proof, "every row of the interrupted import is one product", done and not found, "; ".join(found) or f"{ROWS} rows")
