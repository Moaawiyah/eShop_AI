import { describe, expect, it } from "vitest";

import { failure, json, setup } from "./test-support";
import { fillPath, toQueryString } from "./url";

describe("fillPath and toQueryString", () => {
  it("percent-encodes path parameters", () => {
    expect(fillPath("/a/{slug}", { slug: "x y/../z" })).toBe(
      "/a/x%20y%2F..%2Fz",
    );
    expect(() => fillPath("/a/{slug}", {})).toThrow("Missing path parameter");
  });

  it("rejects empty and dot-only path values (dot-segment normalization)", () => {
    for (const slug of ["", ".", ".."]) {
      expect(() => fillPath("/api/v1/products/{slug}", { slug })).toThrow(
        "Invalid path parameter",
      );
    }
    // Not dot-only: encoded, so it stays a single harmless segment.
    expect(fillPath("/a/{slug}", { slug: "..x" })).toBe("/a/..x");
  });

  it("never sends a request for a dot-only slug", async () => {
    const { client, fetchMock } = setup(() => json({}));
    await expect(
      client.get("/api/v1/products/{slug}", { path: { slug: ".." } }),
    ).rejects.toThrow("Invalid path parameter");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("repeats array keys and drops empty values", () => {
    expect(
      toQueryString({
        brand: ["a", "b"],
        page: 2,
        q: undefined,
        category: null,
        "attr.cpu": "x y",
      }),
    ).toBe("?brand=a&brand=b&page=2&attr.cpu=x+y");
    expect(toQueryString({})).toBe("");
    expect(toQueryString(undefined)).toBe("");
  });
});

describe("typed GET with path and query parameters", () => {
  it("fills the path and serializes the query, including attr keys", async () => {
    const { client, fetchMock } = setup(() => json({ items: [] }));
    await client.get("/api/v1/products", {
      query: {
        category: "laptops",
        brand: ["vexel", "lumora"],
        "attr.ram_gb.min": "8",
        page: 2,
      },
    });
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "http://backend/api/v1/products?category=laptops&brand=vexel&brand=lumora&attr.ram_gb.min=8&page=2",
    );
  });

  it("encodes the slug of a detail request", async () => {
    const { client, fetchMock } = setup(() => json({ slug: "a" }));
    await client.get("/api/v1/products/{slug}", { path: { slug: "a/b" } });
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "http://backend/api/v1/products/a%2Fb",
    );
  });

  it("normalizes a 422 invalid_filter problem to an ApiError", async () => {
    const { client } = setup(() =>
      json(
        {
          title: "Invalid filter",
          detail: "Attribute filters require a category.",
          code: "invalid_filter",
        },
        { status: 422 },
        "application/problem+json",
      ),
    );
    const error = await failure(
      client.get("/api/v1/products", { query: { "attr.x": "1" } }),
    );
    expect(error.status).toBe(422);
    expect(error.code).toBe("invalid_filter");
  });
});
