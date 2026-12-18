"""Verify the checkout concurrency test through the database (NFR-REL-001, PRD 14.1).

Inputs: the k6 log with `OUTCOME {json}` lines and the product id. Checks, all read from
PostgreSQL after the run: no oversell (stock is exactly 0, never negative, paid units equal the
units that were on hand), each idempotency key produced one order, order totals equal the sum of
their lines plus shipping, each approved payment equals its order total, the stock ledger matches
the paid units, and the order numbers the clients saw are exactly the paid orders in the database.
Run with `python3 -I`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys


def query(container: str, database: str, sql: str) -> list[list[str]]:
    out = subprocess.run(
        ["docker", "exec", "-i", container, "psql", "--no-psqlrc", "-U", "postgres", "-d", database,
         "-At", "-F", "|", "-v", "ON_ERROR_STOP=1", "-c", sql],
        capture_output=True, text=True, check=True, timeout=120,
    ).stdout
    return [line.split("|") for line in out.splitlines() if line]


def scalar(container: str, database: str, sql: str) -> str:
    return query(container, database, sql)[0][0]


def read_outcomes(path: str) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if "OUTCOME " in line:
                text = line.split("OUTCOME ", 1)[1].strip().rstrip('"').replace('\\"', '"')
                rows.append(json.loads(text[: text.rindex("}") + 1]))
    return rows


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", required=True)
    parser.add_argument("--database", default="eshop_perf")
    parser.add_argument("--product-id", type=int, required=True)
    parser.add_argument("--units", type=int, default=10)
    parser.add_argument("--attempts", type=int, default=50)
    parser.add_argument("--since", required=True, help="timestamptz: orders created before are ignored")
    parser.add_argument("--log", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    c, d, p, since = args.container, args.database, args.product_id, args.since
    outcomes = read_outcomes(args.log)
    since_sql = f"o.created_at >= '{since}'::timestamptz"
    paid = f"""from orders o join order_items i on i.order_id = o.id
               where i.product_id = {p} and o.status = 'paid' and {since_sql}"""
    db_numbers = {r[0] for r in query(c, d, f"select o.order_number {paid}")}
    client_numbers = {
        r["order_number"] for o in outcomes for r in (o["first"], o["second"]) if r["order_number"]
    }
    per_vu_consistent = all(
        len({r["order_number"] for r in (o["first"], o["second"]) if r["order_number"]}) <= 1
        for o in outcomes
    )
    statuses = sorted({r["status"] for o in outcomes for r in (o["first"], o["second"])})
    winners = [o for o in outcomes if any(r["order_number"] for r in (o["first"], o["second"]))]
    losers = [o for o in outcomes if o not in winners]
    checks = {
        "all_attempts_reported": len(outcomes) == args.attempts,
        "stock_is_zero": scalar(c, d, f"select on_hand from inventory_items where product_id = {p}") == "0",
        "no_negative_stock_anywhere": scalar(c, d, "select count(*) from inventory_items where on_hand < 0") == "0",
        "paid_orders_equal_units": scalar(c, d, f"select count(*) {paid}") == str(args.units),
        "paid_units_equal_units": scalar(c, d, f"select coalesce(sum(i.quantity), 0) {paid}") == str(args.units),
        "ledger_matches_paid_units": scalar(
            c, d, f"select coalesce(-sum(delta), 0) from inventory_movements m where m.product_id = {p} "
            f"and m.reason = 'sale' and m.created_at >= '{since}'::timestamptz") == str(args.units),
        "one_order_per_idempotency_key": scalar(
            c, d, "select count(*) from (select 1 from orders group by user_id, idempotency_key "
            "having count(*) > 1) t") == "0",
        "totals_match_lines": scalar(
            c, d, f"select count(*) from orders o where {since_sql} and (o.total_cents <> o.subtotal_cents + "
            "o.shipping_cents or o.subtotal_cents <> (select coalesce(sum(line_total_cents), 0) "
            "from order_items where order_id = o.id))") == "0",
        "payments_match_totals": scalar(
            c, d, f"select count(*) from orders o join simulated_payments s on s.order_id = o.id where "
            f"{since_sql} and s.amount_cents <> o.total_cents") == "0",
        "clients_saw_exactly_the_paid_orders": client_numbers == db_numbers,
        "replay_returned_the_same_order": per_vu_consistent,
        "winners_equal_units": len(winners) == args.units,
        "losers_were_refused_not_errored": all(
            r["status"] == 409 and r["code"] == "out_of_stock"
            for o in losers for r in (o["first"], o["second"])
        ),
        "no_server_errors": all(s < 500 for s in statuses),
    }
    result = {"test": "checkout-concurrency", "product_id": p, "units": args.units,
              "attempts": args.attempts, "response_statuses": statuses,
              "winners": len(winners), "losers": len(losers), "checks": checks,
              "passed": all(checks.values())}
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=1)
    sys.stdout.write(json.dumps(result) + "\n")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
