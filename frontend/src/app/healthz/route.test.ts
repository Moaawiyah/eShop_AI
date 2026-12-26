import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/server", () => ({ connection: async () => undefined }));

import { config } from "@/proxy";

import * as route from "./route";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("GET /healthz", () => {
  it("answers 200 without calling the backend, even when it is down", async () => {
    const fetchMock = vi.fn(() => Promise.reject(new TypeError("down")));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubEnv("BACKEND_INTERNAL_URL", "not a url");
    const response = await route.GET();
    expect(response.status).toBe(200);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(await response.json()).toEqual({ status: "ok" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("exports no other method, so Next answers 405", () => {
    expect(Object.keys(route)).toEqual(["GET"]);
  });

  it("is left out of the per-request CSP middleware", () => {
    const source = config.matcher[0]?.source ?? "";
    const matches = (path: string) => new RegExp(`^${source}$`).test(path);
    expect(matches("/healthz")).toBe(false);
    expect(matches("/healthz-guide")).toBe(true);
    expect(matches("/status")).toBe(true);
  });
});
