import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";
import { json, setup } from "@/lib/api/test-support";

import {
  readAddress,
  toPostalAddress,
  validateAddress,
  type AddressValues,
} from "./address";
import { isIndeterminate, newIdempotencyKey } from "./idempotency";
import { actionError, describeCommerceError } from "./messages";
import { formatDate, formatDateTime } from "./order-status";

const problem = (status: number, code: string, fieldErrors = []) =>
  new ApiError({ status, code, title: "t", detail: "d", fieldErrors });

const VALID: AddressValues = {
  full_name: "Ada",
  line1: "1 Way",
  line2: "",
  city: "London",
  region: "",
  postal_code: "N1 9GU",
  country_code: "GB",
};

describe("idempotency keys", () => {
  it("are 16 to 64 URL-safe characters and unique per call", () => {
    const a = newIdempotencyKey();
    expect(a).toMatch(/^[A-Za-z0-9_-]{16,64}$/);
    expect(newIdempotencyKey()).not.toBe(a);
  });

  it("only network, rate-limit and server failures are indeterminate", () => {
    expect(isIndeterminate(problem(0, "network_error"))).toBe(true);
    expect(isIndeterminate(problem(429, "rate_limited"))).toBe(true);
    expect(isIndeterminate(problem(503, "x"))).toBe(true);
    expect(isIndeterminate(problem(409, "cart_changed"))).toBe(false);
    expect(isIndeterminate(problem(422, "validation_error"))).toBe(false);
    expect(isIndeterminate(new Error("x"))).toBe(false);
  });
});

describe("address validation", () => {
  it("accepts a valid address and omits empty optional fields", () => {
    expect(validateAddress(VALID)).toBeNull();
    expect(toPostalAddress(VALID)).toMatchObject({ line2: null, region: null });
  });

  it("flags missing required fields, a bad postal code and unknown countries", () => {
    const result = validateAddress({
      ...VALID,
      full_name: "",
      postal_code: "!",
      country_code: "ZZ",
    });
    expect(result?.fields).toMatchObject({
      full_name: "Enter the recipient's full name.",
      country_code: "Choose a country from the list.",
    });
    expect(result?.fields.postal_code).toContain("postal code");
  });

  it("limits the length of text fields", () => {
    expect(
      validateAddress({ ...VALID, city: "x".repeat(121) })?.fields.city,
    ).toBe("Use at most 120 characters.");
  });

  it("reads and trims form data", () => {
    const data = new FormData();
    data.set("full_name", "  Ada  ");
    expect(readAddress(data).full_name).toBe("Ada");
    expect(readAddress(data).line1).toBe("");
  });
});

describe("commerce messages", () => {
  it("never include numbers for stock problems", () => {
    expect(actionError(problem(409, "insufficient_stock"))).not.toMatch(/\d/);
    expect(actionError(problem(409, "out_of_stock"))).not.toMatch(/\d/);
  });

  it("maps field errors without the shipping_address prefix", () => {
    const failure = describeCommerceError(
      problem(422, "validation_error", [
        { field: "body.shipping_address.postal_code", code: "value_error" },
      ] as never),
    );
    expect(failure.fields).toEqual({ postal_code: "This value is not valid." });
  });

  it("falls back to generic messages", () => {
    expect(actionError(new Error("boom"))).toContain("Something went wrong");
    expect(actionError(problem(401, "x"))).toContain("session has ended");
  });
});

describe("dates", () => {
  it("format in fixed UTC and tolerate junk", () => {
    expect(formatDateTime("2026-12-01T10:05:00Z")).toBe(
      "Dec 1, 2026, 10:05 AM UTC",
    );
    expect(formatDate("2026-12-01T23:59:00Z")).toBe("Dec 1, 2026");
    expect(formatDate("nope")).toBe("Unknown date");
  });
});

describe("API client extra headers", () => {
  it("sends per-request headers such as Idempotency-Key", async () => {
    const { client, lastHeaders } = setup(() => json({}, { status: 201 }), {
      csrfToken: () => "tok",
    });
    await client.request("POST", "/orders", {
      body: {},
      headers: { "Idempotency-Key": "abcdefghijklmnop" },
    });
    expect(lastHeaders().get("Idempotency-Key")).toBe("abcdefghijklmnop");
    expect(lastHeaders().get("X-CSRF-Token")).toBe("tok");
  });
});
