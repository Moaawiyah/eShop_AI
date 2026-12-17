"""Self-tests of the measurement tools (run: `python3 -m unittest discover -s tests/performance/tools`)."""

from __future__ import annotations

import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

import import_run
import summarize
import verify_checkout


def api_run(list_p95: float, detail_p95: float, cart_p95: float, errors: float) -> dict:
    group = lambda p95: {"p95": p95}  # noqa: E731
    return {"groups": {"list": group(list_p95), "detail": group(detail_p95), "cart": group(cart_p95)},
            "server_error_rate": errors}


class SummarizeTests(unittest.TestCase):
    def test_median_of_three_decides_not_the_worst_run(self) -> None:
        runs = [api_run(250, 100, 300, 0), api_run(310, 120, 320, 0.001), api_run(280, 110, 310, 0)]
        rows = {r["metric"]: r for r in summarize.api_rows(runs)}
        self.assertEqual(rows["Listing and search p95"]["median"], 280)
        self.assertTrue(rows["Listing and search p95"]["passed"])  # one slow run does not fail the median
        self.assertTrue(rows["Server errors and timeouts"]["passed"])

    def test_a_failing_median_fails(self) -> None:
        runs = [api_run(320, 100, 300, 0), api_run(310, 120, 320, 0), api_run(250, 110, 310, 0)]
        rows = {r["metric"]: r for r in summarize.api_rows(runs)}
        self.assertFalse(rows["Listing and search p95"]["passed"])

    def test_error_rate_is_a_strict_limit(self) -> None:
        runs = [api_run(1, 1, 1, 0.01)] * 3  # exactly 1 % is not below 1 %
        rows = {r["metric"]: r for r in summarize.api_rows(runs)}
        self.assertFalse(rows["Server errors and timeouts"]["passed"])

    def test_single_rows_read_assistant_and_import_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for n, p95 in enumerate((900, 1100, 950), start=1):
                (directory / f"assistant-run{n}.json").write_text(json.dumps({"p95": p95}))
            for n, rate in enumerate((9000, 8000, 7000), start=1):
                (directory / f"import-run{n}.json").write_text(
                    json.dumps({"end_to_end_rate_per_minute": rate, "status": "succeeded"}))
            rows = {r["metric"]: r for r in summarize.single_rows(directory)}
        self.assertEqual(rows["AI mock assistant p95"]["median"], 950)
        self.assertTrue(rows["Import throughput (end to end)"]["passed"])

    def test_a_failed_import_job_fails_even_when_fast(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for n in (1, 2, 3):
                (directory / f"import-run{n}.json").write_text(
                    json.dumps({"end_to_end_rate_per_minute": 9000, "status": "failed"}))
            rows = summarize.single_rows(directory)
        self.assertFalse(rows[0]["passed"])


class ImportCsvTests(unittest.TestCase):
    def test_csv_has_the_requested_unique_valid_rows(self) -> None:
        rows = list(csv.DictReader(io.StringIO(import_run.build_csv(50, 2).decode())))
        self.assertEqual(len(rows), 50)
        self.assertEqual(len({r["external_id"] for r in rows}), 50)
        self.assertEqual(len({r["mpn"] for r in rows}), 50)
        self.assertTrue(all(int(r["price_cents"]) > 0 and r["category"] == "perf-laptops" for r in rows))

    def test_runs_use_separate_identifiers(self) -> None:
        first = {r["external_id"] for r in csv.DictReader(io.StringIO(import_run.build_csv(5, 1).decode()))}
        second = {r["external_id"] for r in csv.DictReader(io.StringIO(import_run.build_csv(5, 2).decode()))}
        self.assertFalse(first & second)


class OutcomeLogTests(unittest.TestCase):
    def test_outcome_lines_are_read_from_a_k6_log(self) -> None:
        record = {"vu": 1, "first": {"status": 201, "order_number": "ES-0000000001", "code": None},
                  "second": {"status": 200, "order_number": "ES-0000000001", "code": None}}
        line = 'time="2026-12-17T10:00:00Z" level=info msg="OUTCOME ' + json.dumps(record).replace('"', '\\"') \
            + '" source=console'
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "k6.log"
            log.write_text("noise\n" + line + "\nmore noise\n")
            self.assertEqual(verify_checkout.read_outcomes(str(log)), [record])

    def test_a_log_without_outcomes_gives_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "k6.log"
            log.write_text("nothing here\n")
            self.assertEqual(verify_checkout.read_outcomes(str(log)), [])


if __name__ == "__main__":
    unittest.main()
