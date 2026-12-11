import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";

import {
  parseInventoryQuery,
  parseMovementsQuery,
  serializeInventoryQuery,
  serializeMovementsQuery,
  toInventoryApiQuery,
  toMovementsApiQuery,
} from "./inventory-query";
import { adminErrorMessage } from "./messages";
import {
  parseCustomersQuery,
  parseOrdersQuery,
  serializeCustomersQuery,
  serializeOrdersQuery,
  toOrdersApiQuery,
} from "./orders-query";
import { checkAdjustment, parseThreshold } from "./stock-adjust";

describe("inventory query", () => {
  it("defaults to the attention view and omits the default from the URL", () => {
    const query = parseInventoryQuery({});
    expect(query).toEqual({ q: undefined, status: "attention", page: 1 });
    expect(serializeInventoryQuery(query)).toBe("");
  });

  it("round-trips filters through the URL", () => {
    const query = parseInventoryQuery({
      q: "  cable ",
      status: "all",
      page: "3",
    });
    const search = serializeInventoryQuery(query);
    expect(search).toBe("q=cable&status=all&page=3");
    expect(
      parseInventoryQuery(Object.fromEntries(new URLSearchParams(search))),
    ).toEqual(query);
  });

  it("drops invalid values and maps 'all' to no API status", () => {
    expect(parseInventoryQuery({ status: "bogus", page: "-2" })).toMatchObject({
      status: "attention",
      page: 1,
    });
    expect(
      toInventoryApiQuery(parseInventoryQuery({ status: "all" })).status,
    ).toBeUndefined();
    expect(toInventoryApiQuery(parseInventoryQuery({})).status).toBe(
      "attention",
    );
  });
});

describe("movements and orders queries", () => {
  it("converts inclusive days to an exclusive UTC range", () => {
    const query = parseMovementsQuery({
      product_id: "7",
      reason: "damaged",
      from: "2026-12-01",
      to: "2026-12-31",
      page: "2",
    });
    expect(serializeMovementsQuery(query)).toBe(
      "product_id=7&reason=damaged&from=2026-12-01&to=2026-12-31&page=2",
    );
    expect(toMovementsApiQuery(query)).toMatchObject({
      product_id: 7,
      from: "2026-12-01T00:00:00Z",
      to: "2027-01-01T00:00:00Z",
    });
    expect(
      parseMovementsQuery({ reason: "x", from: "2026-02-30" }),
    ).toMatchObject({
      reason: undefined,
      from: undefined,
    });
  });

  it("round-trips order filters and rejects unknown statuses", () => {
    const query = parseOrdersQuery({
      q: "ES-1",
      status: "paid",
      from: "2026-12-02",
    });
    const search = serializeOrdersQuery(query);
    expect(search).toBe("q=ES-1&status=paid&from=2026-12-02");
    expect(
      parseOrdersQuery(Object.fromEntries(new URLSearchParams(search))),
    ).toEqual(query);
    expect(parseOrdersQuery({ status: "hacked" }).status).toBeUndefined();
    expect(toOrdersApiQuery(query).from).toBe("2026-12-02T00:00:00Z");
  });

  it("round-trips the customer email filter", () => {
    const query = parseCustomersQuery({ email: "a@example.test", page: "2" });
    expect(serializeCustomersQuery(query)).toBe(
      "email=a%40example.test&page=2",
    );
  });
});

describe("checkAdjustment", () => {
  it("is incomplete without a delta or a reason", () => {
    expect(checkAdjustment("", "received", 5)).toMatchObject({
      ok: false,
      error: null,
    });
    expect(checkAdjustment("3", "", 5)).toMatchObject({
      ok: false,
      error: null,
      resulting: 8,
    });
  });

  it("enforces the sign rules per reason", () => {
    expect(checkAdjustment("-1", "received", 5)).toMatchObject({ ok: false });
    expect(checkAdjustment("-1", "returned", 5)).toMatchObject({ ok: false });
    expect(checkAdjustment("1", "damaged", 5)).toMatchObject({ ok: false });
    expect(checkAdjustment("1", "lost", 5)).toMatchObject({ ok: false });
    expect(checkAdjustment("+2", "received", 5)).toEqual({
      ok: true,
      delta: 2,
      reason: "received",
      resulting: 7,
    });
    expect(checkAdjustment("-2", "lost", 5)).toMatchObject({
      ok: true,
      resulting: 3,
    });
    expect(checkAdjustment("4", "correction", 5)).toMatchObject({ ok: true });
    expect(checkAdjustment("-4", "correction", 5)).toMatchObject({ ok: true });
  });

  it("rejects zero, non-integers, out-of-range and negative results", () => {
    expect(checkAdjustment("0", "correction", 5)).toMatchObject({ ok: false });
    expect(checkAdjustment("1.5", "correction", 5)).toMatchObject({
      ok: false,
    });
    expect(checkAdjustment("100001", "received", 5)).toMatchObject({
      ok: false,
    });
    expect(checkAdjustment("-6", "damaged", 5)).toMatchObject({
      ok: false,
      resulting: -1,
    });
  });

  it("validates the threshold range", () => {
    expect(parseThreshold("0")).toBe(0);
    expect(parseThreshold("10000")).toBe(10000);
    expect(parseThreshold("10001")).toBeNull();
    expect(parseThreshold("-1")).toBeNull();
    expect(parseThreshold("")).toBeNull();
  });
});

describe("operations error messages", () => {
  const cases: [number, string, RegExp][] = [
    [409, "stock_would_be_negative", /below zero/],
    [409, "stock_limit_exceeded", /maximum/],
    [422, "invalid_adjustment", /not valid/],
    [422, "invalid_time_range", /start date/],
    [409, "invalid_transition", /Reload/],
    [404, "order_not_found", /order/],
    [409, "cannot_disable_self", /your own/],
    [409, "last_administrator", /last active administrator/],
    [404, "customer_not_found", /customer/],
    [403, "permission_denied", /permission/],
  ];
  it.each(cases)("maps %i %s to a fixed message", (status, code, pattern) => {
    const error = new ApiError({
      status,
      code,
      title: "t",
      detail: "<b>raw</b>",
    });
    const message = adminErrorMessage(error);
    expect(message).toMatch(pattern);
    expect(message).not.toContain("raw");
  });
});
