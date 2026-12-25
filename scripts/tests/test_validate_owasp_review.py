"""Mutation tests for the OWASP review check (NFR-SEC-020, SHOP-082).

Each test plants one defect in a temporary copy of the documentation and
expects the validator to report it. The real repository is never modified.

Run: python3 -m unittest discover -s scripts/tests
"""

from __future__ import annotations

import unittest

from test_validate_docs import MutationCase, run_all

REVIEW = "docs/evaluations/owasp-review-2026-12.md"
LINK = "(evaluations/owasp-review-2026-12.md)"
RESULT, OPEN, ACCEPTED = 3, 4, 5  # cell positions in a category row


class OwaspReviewTests(MutationCase):
    def row(self, category: str) -> str:
        lines = (self.root / REVIEW).read_text(encoding="utf-8").splitlines()
        (found,) = [line for line in lines if line.startswith(f"| {category} ")]
        return found

    def set_cell(self, category: str, position: int, value: str) -> None:
        row = self.row(category)
        cells = row.strip("|").split("|")
        cells[position] = f" {value} "
        self.mutate(REVIEW, row, "|" + "|".join(cells) + "|")

    def test_missing_row(self) -> None:
        self.mutate(REVIEW, self.row("A06") + "\n", "")
        self.mutate(REVIEW, self.row("LLM10") + "\n", "")
        self.assert_reported("no row for A06 Insecure Design")
        self.assert_reported("no row for LLM10 Unbounded Consumption")

    def test_duplicate_row(self) -> None:
        self.mutate(REVIEW, self.row("A03"), self.row("A03") + "\n" + self.row("A03"))
        self.assert_reported("2 rows for A03 Software Supply Chain Failures")

    def test_unknown_or_renamed_category(self) -> None:
        self.mutate(REVIEW, "| A10 Mishandling of", "| A10 Handling of")
        self.assert_reported("unknown category 'A10 Handling of Exceptional Conditions'")
        self.assert_reported("no row for A10 Mishandling of Exceptional Conditions")

    def test_empty_result(self) -> None:
        self.set_cell("A01", RESULT, "")
        self.assert_reported("A01: empty cell 'Result'")

    def test_wrong_status(self) -> None:
        self.set_cell("LLM05", RESULT, "Done")
        self.assert_reported("LLM05: unknown result 'Done'")

    def test_empty_open_and_accepted_cells(self) -> None:
        self.set_cell("A05", OPEN, "")
        self.set_cell("LLM01", ACCEPTED, "")
        self.assert_reported("A05: empty cell 'Open items'")
        self.assert_reported("LLM01: empty cell 'Accepted items'")

    def test_result_must_agree_with_the_open_items(self) -> None:
        self.set_cell("A05", OPEN, "Low: something")
        self.set_cell("LLM02", OPEN, "none")
        self.assert_reported("A05: 'Met' but it lists open items")
        self.assert_reported("LLM02: 'Partly met' but it lists no open item")

    def test_none_is_read_in_any_case(self) -> None:
        self.set_cell("A05", OPEN, "None")
        self.set_cell("LLM02", OPEN, "NONE")
        self.assertFalse([e for e in run_all(self.root).errors if " A05: " in e])
        self.assert_reported("LLM02: 'Partly met' but it lists no open item")

    def test_a_dash_is_not_an_answer(self) -> None:
        self.set_cell("A01", OPEN, "-")
        self.set_cell("LLM08", ACCEPTED, "\u2014")
        self.assert_reported("A01: empty cell 'Open items'")
        self.assert_reported("LLM08: empty cell 'Accepted items'")

    def test_not_applicable_has_no_open_items(self) -> None:
        self.set_cell("LLM08", OPEN, "Low: something")
        self.assert_reported("LLM08: 'Not applicable' but it lists open items")

    def test_summary_in_the_security_document_must_match(self) -> None:
        self.mutate("docs/SECURITY.md", "| A05 | A01, A02, ", "| A05, A02 | A01, ")
        self.assert_reported("summary in docs/SECURITY.md: Web (A01 to A10), Met: A02, A05")

    def test_summary_row_must_exist(self) -> None:
        self.mutate("docs/SECURITY.md", "| LLM (LLM01 to LLM10) |", "| Models |")
        self.assert_reported("no row 'LLM (LLM01 to LLM10)'")

    def test_summary_row_with_a_missing_cell(self) -> None:
        text = (self.root / "docs/SECURITY.md").read_text(encoding="utf-8")
        row = next(line for line in text.splitlines() if line.startswith("| LLM (LLM01 to LLM10) |"))
        self.mutate("docs/SECURITY.md", row, row.rsplit("|", 2)[0] + "|")
        self.assert_reported("LLM (LLM01 to LLM10) has 2 results instead of 3")

    def test_overall_counts_must_match(self) -> None:
        self.mutate(REVIEW, "Web: 1 Met, 9 Partly met", "Web: 2 Met, 8 Partly met")
        self.assert_reported("'Overall result' must say")

    def test_row_with_a_missing_cell(self) -> None:
        row = self.row("A04")
        self.mutate(REVIEW, row, row.rsplit("|", 2)[0] + "|")
        self.assert_reported("A04: 5 cells instead of 6")

    def test_security_document_must_link_the_review(self) -> None:
        self.mutate("docs/SECURITY.md", LINK, "(PRD.md)")
        self.assert_reported("docs/SECURITY.md does not link")

    def test_missing_review_file(self) -> None:
        (self.root / REVIEW).unlink()
        self.assert_reported(f"required file {REVIEW} is missing")


if __name__ == "__main__":
    unittest.main()
