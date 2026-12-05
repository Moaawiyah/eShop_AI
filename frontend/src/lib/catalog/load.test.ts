import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";

import { load } from "./load";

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
