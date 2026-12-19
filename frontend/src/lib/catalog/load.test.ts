import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";

import { load, loadListing } from "./load";

function apiError(status: number, code: string) {
  return new ApiError({ status, code, title: "t", detail: "d" });
}

describe("load", () => {
  it("returns data on success", async () => {
    expect(await load(async () => 42)).toEqual({ kind: "ok", data: 42 });
  });

  it("maps 404 and 422 to results the page can render", async () => {
    const notFound = await load(async () => {
      throw apiError(404, "category_not_found");
    });
    expect(notFound).toEqual({ kind: "not_found" });
    const invalid = await load(async () => {
      throw apiError(422, "invalid_filter");
    });
    expect(invalid).toEqual({ kind: "invalid" });
  });

  it("rethrows unexpected failures to the error boundary", async () => {
    await expect(
      load(async () => {
        throw apiError(500, "internal_error");
      }),
    ).rejects.toMatchObject({ status: 500 });
    await expect(
      load(async () => {
        throw new Error("boom");
      }),
    ).rejects.toThrow("boom");
  });
});

describe("loadListing", () => {
  const limited = (retryAfterSeconds?: number) => async () => {
    throw new ApiError({
      status: 429,
      code: "rate_limited",
      title: "t",
      detail: "d",
      retryAfterSeconds,
    });
  };

  it("maps a refused search to the wait instead of the error page", async () => {
    expect(await loadListing(limited(42))).toEqual({
      kind: "rate_limited",
      retryAfterSeconds: 42,
    });
    expect(await loadListing(limited())).toEqual({
      kind: "rate_limited",
      retryAfterSeconds: null,
    });
  });

  it("otherwise behaves like load", async () => {
    expect(await loadListing(async () => 1)).toEqual({ kind: "ok", data: 1 });
    await expect(
      loadListing(async () => {
        throw apiError(503, "service_unavailable");
      }),
    ).rejects.toMatchObject({ status: 503 });
  });

  it("leaves a 429 of any other read to the error boundary, never a 404", async () => {
    await expect(load(limited(5))).rejects.toMatchObject({ status: 429 });
  });
});
