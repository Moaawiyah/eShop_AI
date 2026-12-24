import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MAX_BODY_BYTES, MAX_UPLOAD_BYTES } from "./body";
import { POST } from "./route";

const fetchMock = vi.fn<typeof fetch>();
const UPLOAD = ["admin", "imports", "dry-runs"];

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  vi.stubEnv("BACKEND_INTERNAL_URL", "http://backend:8000/");
  fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
});

afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

/** A request without `Content-Length`: the body arrives in 64 KiB pieces. */
function streamed(total: number): RequestInit {
  let left = total;
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (left <= 0) return controller.close();
      const size = Math.min(left, 65_536);
      left -= size;
      controller.enqueue(new Uint8Array(size));
    },
  });
  return { method: "POST", body, duplex: "half" } as RequestInit;
}

function declared(total: number): RequestInit {
  return {
    method: "POST",
    body: "x",
    headers: { "content-length": String(total) },
  };
}

function send(path: string[], init: RequestInit) {
  return POST(new Request(`http://web/api/v1/${path.join("/")}`, init), {
    params: Promise.resolve({ path }),
  });
}

function forwardedBytes(): number {
  const body = fetchMock.mock.calls[0]?.[1]?.body as Uint8Array;
  return body.byteLength;
}

describe.each([
  ["with Content-Length", declared],
  ["without Content-Length", streamed],
])("proxy body limit %s", (_, request) => {
  it.each([
    [["auth", "sign-in"], MAX_BODY_BYTES],
    [UPLOAD, MAX_UPLOAD_BYTES],
  ])("answers 413 over the limit of %j", async (path, limit) => {
    const response = await send(path, request(limit + 1));
    expect(response.status).toBe(413);
    expect(await response.json()).toMatchObject({ code: "request_too_large" });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("proxy body limit", () => {
  it("forwards a whole body at the limit", async () => {
    const response = await send(["cart"], streamed(MAX_BODY_BYTES));
    expect(response.status).toBe(204);
    expect(forwardedBytes()).toBe(MAX_BODY_BYTES);
  });

  it("allows an import upload above the general limit", async () => {
    const response = await send(UPLOAD, streamed(MAX_UPLOAD_BYTES));
    expect(response.status).toBe(204);
    expect(forwardedBytes()).toBe(MAX_UPLOAD_BYTES);
  });
});
