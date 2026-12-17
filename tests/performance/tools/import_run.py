"""Import throughput on PE-1 (AC-026, NFR-PERF-009): one 10,000-row valid CSV, one worker.

Signs in as the perf administrator, uploads the CSV (dry run), confirms it and polls the job until
the worker has finished. Two rates are reported, in records per minute:

* `job_rate_per_minute`: the job itself, `started_at` to `finished_at` (parse, validate, upsert,
  commit; the method of backend/tests/integration/test_imports_perf.py);
* `end_to_end_rate_per_minute`: from the start of the upload to the finished job (dry-run analysis,
  confirmation and queue latency included). AC-026 is judged on this stricter figure.

Run with `python3 -I`. The password comes from the environment, never from the command line.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time
from datetime import datetime
from http.cookiejar import CookieJar
from urllib.request import HTTPCookieProcessor, Request, build_opener

MINIMUM_PER_MINUTE = 1_000
COLUMNS = ["external_id", "name", "brand", "category", "price_cents", "gtin", "mpn", "spec.ram_gb"]


def build_csv(records: int, run: int) -> bytes:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=COLUMNS)
    writer.writeheader()
    for n in range(1, records + 1):
        writer.writerow(
            {
                "external_id": f"imp{run}-{n}",
                "name": f"Imported Laptop R{run}-{n}",
                "brand": f"Importbrand{run}",
                "category": "perf-laptops",
                "price_cents": 100_000 + n,
                "gtin": "",
                "mpn": f"IMP{run}-{n}",
                "spec.ram_gb": 16,
            }
        )
    return out.getvalue().encode()


class Client:
    def __init__(self, base: str) -> None:
        self.base = base
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        self.csrf = ""

    def call(self, method: str, path: str, body: bytes | None = None, kind: str = "json") -> dict:
        headers = {"X-CSRF-Token": self.csrf}
        if body is not None:
            headers["Content-Type"] = "text/csv" if kind == "csv" else "application/json"
        request = Request(f"{self.base}/api/v1{path}", body, headers, method=method)
        with self.opener.open(request, timeout=120) as response:
            return json.loads(response.read() or b"{}")

    def sign_in(self, email: str, password: str) -> None:
        self.csrf = self.call("GET", "/auth/csrf")["csrf_token"]
        self.call("POST", "/auth/sign-in", json.dumps({"email": email, "password": password}).encode())
        self.csrf = self.call("GET", "/auth/csrf")["csrf_token"]


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--run", type=int, required=True)
    parser.add_argument("--records", type=int, default=10_000)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    client = Client(args.base)
    client.sign_in(args.email, os.environ["ESHOP_ADMIN_PASSWORD"])
    started = time.monotonic()
    query = f"?filename=perf-run{args.run}.csv&source=perf-import-{args.run}"
    report = client.call("POST", f"/admin/imports/dry-runs{query}", build_csv(args.records, args.run), "csv")
    would_create = report["summary"]["would_create"]
    job = client.call("POST", "/admin/imports", json.dumps({"upload_id": report["upload_id"]}).encode())
    while job["status"] in ("queued", "running"):
        if time.monotonic() - started > args.timeout:
            raise SystemExit("import did not finish in time")
        time.sleep(1)
        job = client.call("GET", f"/admin/imports/{job['id']}")
    elapsed = time.monotonic() - started
    seconds = (parse_time(job["finished_at"]) - parse_time(job["started_at"])).total_seconds()
    result = {
        "test": "import", "run": args.run, "records": args.records, "status": job["status"],
        "would_create": would_create, "counts": job["counts"],
        "job_seconds": seconds, "job_rate_per_minute": args.records / seconds * 60,
        "end_to_end_seconds": elapsed, "end_to_end_rate_per_minute": args.records / elapsed * 60,
    }
    result["passed"] = (
        job["status"] == "succeeded"
        and job["counts"]["created"] == args.records
        and result["end_to_end_rate_per_minute"] >= MINIMUM_PER_MINUTE
    )
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=1)
    sys.stdout.write(json.dumps(result) + "\n")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
