"""Check of the OWASP review (NFR-SEC-020, SHOP-082): every category has a complete row."""

from __future__ import annotations

from collections import Counter

from .core import Context, between, table_body

REVIEW = "docs/evaluations/owasp-review-2026-12.md"
SECURITY = "docs/SECURITY.md"
WEB_HEADING = "## OWASP Top 10:2025\n"
LLM_HEADING = "## OWASP Top 10 for LLM Applications 2025\n"
COLUMNS = ("Category", "Applies here?", "Controls in place", "Result", "Open items",
           "Accepted items")
RESULTS = ("Met", "Partly met", "Not applicable")

WEB_2025 = (
    "A01 Broken Access Control",
    "A02 Security Misconfiguration",
    "A03 Software Supply Chain Failures",
    "A04 Cryptographic Failures",
    "A05 Injection",
    "A06 Insecure Design",
    "A07 Authentication Failures",
    "A08 Software or Data Integrity Failures",
    "A09 Security Logging and Alerting Failures",
    "A10 Mishandling of Exceptional Conditions",
)
LLM_2025 = (
    "LLM01 Prompt Injection",
    "LLM02 Sensitive Information Disclosure",
    "LLM03 Supply Chain",
    "LLM04 Data and Model Poisoning",
    "LLM05 Improper Output Handling",
    "LLM06 Excessive Agency",
    "LLM07 System Prompt Leakage",
    "LLM08 Vector and Embedding Weaknesses",
    "LLM09 Misinformation",
    "LLM10 Unbounded Consumption",
)


def _row_problems(cells: list[str]) -> list[str]:
    if len(cells) != len(COLUMNS):
        return [f"{len(cells)} cells instead of {len(COLUMNS)}"]
    problems = [f"empty cell {name!r}" for name, cell in zip(COLUMNS, cells) if not cell]
    result, open_items = cells[3], cells[4]
    if result and result not in RESULTS:
        problems.append(f"unknown result {result!r} (allowed: {', '.join(RESULTS)})")
    if result == "Met" and open_items not in ("", "none"):
        problems.append("'Met' but it lists open items")
    if result == "Partly met" and open_items == "none":
        problems.append("'Partly met' but it lists no open item")
    return problems


def _check_table(ctx: Context, block: str, categories: tuple[str, ...]) -> None:
    rows = table_body(block)
    counts = Counter(row[0] for row in rows)
    for category in categories:
        if counts[category] != 1:
            found = f"{counts[category]} rows" if counts[category] else "no row"
            ctx.report.error("owasp", f"{REVIEW}: {found} for {category}")
    for cells in rows:
        if cells[0] not in categories:
            ctx.report.error("owasp", f"{REVIEW}: unknown category {cells[0]!r}")
        for problem in _row_problems(cells):
            ctx.report.error("owasp", f"{REVIEW}: {cells[0].split(' ')[0]}: {problem}")


def check_owasp_review(ctx: Context) -> None:
    """Both tables list the official 2025 categories once, with result, open and accepted items."""
    review = ctx.text(REVIEW)
    _check_table(ctx, between(review, WEB_HEADING, "\n## ", where=REVIEW), WEB_2025)
    _check_table(ctx, between(review, LLM_HEADING, "\n## ", where=REVIEW), LLM_2025)
    if f"({REVIEW.removeprefix('docs/')})" not in ctx.text(SECURITY):
        ctx.report.error("owasp", f"{SECURITY} does not link {REVIEW} (NFR-SEC-020)")
    ctx.report.note(f"OWASP review: {len(WEB_2025)} + {len(LLM_2025)} categories expected")
