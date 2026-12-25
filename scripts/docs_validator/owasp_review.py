"""Check of the OWASP review (NFR-SEC-020, SHOP-082): every category has a complete row."""

from __future__ import annotations

from collections import Counter

from .core import Context, between, table_body

REVIEW = "docs/evaluations/owasp-review-2026-12.md"
SECURITY = "docs/SECURITY.md"
WEB_HEADING = "## OWASP Top 10:2025\n"
SUMMARY_HEADING = "### 20.1 OWASP review"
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


def _cells(row: list[str]) -> list[str]:
    """The row's cells; a dash is no answer, and "none" counts in any case."""
    known = {"-": "", "\u2013": "", "\u2014": "", "none": "none"}
    return [known.get(cell.lower(), cell) for cell in row]


def _row_problems(cells: list[str]) -> list[str]:
    if len(cells) != len(COLUMNS):
        return [f"{len(cells)} cells instead of {len(COLUMNS)}"]
    problems = [f"empty cell {name!r}" for name, cell in zip(COLUMNS, cells) if not cell]
    result, open_items = cells[3], cells[4]
    if result and result not in RESULTS:
        problems.append(f"unknown result {result!r} (allowed: {', '.join(RESULTS)})")
    if result in ("Met", "Not applicable") and open_items not in ("", "none"):
        problems.append(f"{result!r} but it lists open items")
    if result == "Partly met" and open_items == "none":
        problems.append("'Partly met' but it lists no open item")
    return problems


def _check_table(ctx: Context, block: str, categories: tuple[str, ...]) -> dict[str, list[str]]:
    """Report problems of one table; return the category IDs by result, in the official order."""
    rows = [_cells(row) for row in table_body(block)]
    counts = Counter(row[0] for row in rows)
    for category in categories:
        if counts[category] != 1:
            found = f"{counts[category]} rows" if counts[category] else "no row"
            ctx.report.error("owasp", f"{REVIEW}: {found} for {category}")
    results: dict[str, list[str]] = {result: [] for result in RESULTS}
    for cells in rows:
        if cells[0] not in categories:
            ctx.report.error("owasp", f"{REVIEW}: unknown category {cells[0]!r}")
        for problem in _row_problems(cells):
            ctx.report.error("owasp", f"{REVIEW}: {cells[0].split(' ')[0]}: {problem}")
        if len(cells) == len(COLUMNS) and cells[3] in results:
            results[cells[3]].append(cells[0].split(" ")[0])
    return results


def _check_summary(ctx: Context, results: dict[str, dict[str, list[str]]]) -> None:
    """The summary table of SECURITY 20.1 names the same categories as the review's rows."""
    section = between(ctx.text(SECURITY), SUMMARY_HEADING, "\n## ", where=SECURITY)
    summary = {row[0]: row[1:] for row in table_body(section.split("\n**Findings", 1)[0])}
    for name, by_result in results.items():
        if name not in summary:
            ctx.report.error("owasp", f"summary in {SECURITY}: no row {name!r}")
            continue
        if len(summary[name]) != len(RESULTS):
            ctx.report.error("owasp", f"summary in {SECURITY}: {name} has {len(summary[name])} "
                             f"results instead of {len(RESULTS)}")
            continue
        for result, cell in zip(RESULTS, summary[name]):
            stated = sorted(i.strip() for i in cell.split(",") if i.strip().lower() != "none")
            if stated != sorted(by_result[result]):
                ctx.report.error("owasp", f"summary in {SECURITY}: {name}, {result}: "
                                 f"{', '.join(stated) or 'none'} differs from {REVIEW} "
                                 f"({', '.join(by_result[result]) or 'none'})")


def _overall(name: str, by_result: dict[str, list[str]]) -> str:
    return f"{name}: " + ", ".join(f"{len(ids)} {r}" for r, ids in by_result.items() if ids)


def check_owasp_review(ctx: Context) -> None:
    """Both tables list the official 2025 categories once, with result, open and accepted items;
    the counts and the summary in SECURITY.md agree with them."""
    review = ctx.text(REVIEW)
    web = _check_table(ctx, between(review, WEB_HEADING, "\n## ", where=REVIEW), WEB_2025)
    llm = _check_table(ctx, between(review, LLM_HEADING, "\n## ", where=REVIEW), LLM_2025)
    overall = f"{_overall('Web', web)}. {_overall('LLM', llm)}"
    if f"| Overall result | {overall} |" not in review:
        ctx.report.error("owasp", f"{REVIEW}: 'Overall result' must say {overall!r}")
    if f"({REVIEW.removeprefix('docs/')})" not in ctx.text(SECURITY):
        ctx.report.error("owasp", f"{SECURITY} does not link {REVIEW} (NFR-SEC-020)")
    _check_summary(ctx, {"Web (A01 to A10)": web, "LLM (LLM01 to LLM10)": llm})
    ctx.report.note(f"OWASP review: {overall}")
