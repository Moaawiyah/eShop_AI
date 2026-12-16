import { describe, expect, it } from "vitest";

import {
  parseJobsQuery,
  parsePriceHistoryQuery,
  serializeJobsQuery,
  serializePriceHistoryQuery,
  toJobsApiQuery,
  toPriceHistoryApiQuery,
} from "./jobs-query";

describe("jobs query", () => {
  it("parses valid filters and round-trips them", () => {
    const query = parseJobsQuery({
      status: "failed",
      job_type: "import_products",
      from: "2026-12-01",
      to: "2026-12-31",
      page: "3",
    });
    expect(query).toEqual({
      status: "failed",
      jobType: "import_products",
      from: "2026-12-01",
      to: "2026-12-31",
      page: 3,
    });
    expect(
      parseJobsQuery(
        Object.fromEntries(new URLSearchParams(serializeJobsQuery(query))),
      ),
    ).toEqual(query);
  });

  it("drops invalid values", () => {
    expect(
      parseJobsQuery({
        status: "weird",
        job_type: "Bad Type!",
        from: "2026-13-40",
        to: "yesterday",
        page: "-2",
      }),
    ).toEqual({ page: 1 });
  });

  it("sends the end date as the next day (exclusive) in UTC", () => {
    const api = toJobsApiQuery({
      page: 2,
      from: "2026-12-01",
      to: "2026-12-31",
    });
    expect(api.from).toBe("2026-12-01T00:00:00Z");
    expect(api.to).toBe("2027-01-01T00:00:00Z");
    expect(api.page).toBe(2);
  });
});

describe("price history query", () => {
  it("parses the product, source and simulated filters", () => {
    const query = parsePriceHistoryQuery({
      product_id: "7",
      source: "price-simulator",
      simulated: "true",
    });
    expect(query).toEqual({
      productId: 7,
      source: "price-simulator",
      simulated: true,
      from: undefined,
      to: undefined,
      page: 1,
    });
    expect(serializePriceHistoryQuery(query)).toBe(
      "product_id=7&source=price-simulator&simulated=true",
    );
    expect(toPriceHistoryApiQuery(query).simulated).toBe(true);
  });

  it("keeps simulated=false and drops garbage", () => {
    expect(parsePriceHistoryQuery({ simulated: "false" }).simulated).toBe(
      false,
    );
    expect(serializePriceHistoryQuery({ simulated: false, page: 1 })).toBe(
      "simulated=false",
    );
    expect(
      parsePriceHistoryQuery({
        product_id: "abc",
        source: "A B",
        simulated: "maybe",
      }),
    ).toMatchObject({
      productId: undefined,
      source: undefined,
      simulated: undefined,
    });
  });
});
