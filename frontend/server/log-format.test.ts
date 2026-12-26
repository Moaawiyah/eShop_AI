// @vitest-environment node
import { createRequire } from "node:module";
import { describe, expect, it } from "vitest";

const { errorFields } = createRequire(import.meta.url)("./log-format.cjs") as {
  errorFields: (error: unknown) => {
    exc_type: string;
    exc_frames?: string[];
  };
};

const frames = (error: unknown) => errorFields(error).exc_frames;

describe("stack frames", () => {
  it("are not damaged by a short message that occurs inside them", () => {
    const stack = "Error: a\n    at pa (/app/pages/page.js:1:2)";
    expect(frames({ message: "a", stack })).toEqual([
      "pa (/app/pages/page.js:1:2)",
    ]);
  });

  it("keep paths with parentheses and async frames without a name", () => {
    const stack = [
      "Error: m",
      "    at f (/app/.next/server/src_app_(storefront)_error_tsx_1._.js:1:2)",
      "    at /app/.next/server/app/(storefront)/page.js:3:4",
      "    at async /app/server.js:5:6",
    ].join("\n");
    expect(frames({ message: "m", stack })).toHaveLength(3);
  });

  it.each([
    ["another text", "changed"],
    ["nothing", ""],
  ])("are left out when the message was changed to %s", (_, message) => {
    const error = new Error("orig\n    at SECRET (/x.js:1:1)");
    void error.stack;
    error.message = message;
    expect(JSON.stringify(errorFields(error))).not.toContain("SECRET");
    expect(frames(error)).toBeUndefined();
  });

  it("are kept for errors with an empty message or a Node error code", () => {
    expect(frames(new Error())?.length).toBeGreaterThan(0);
    const stack = "TypeError [ERR_X]: bad\n    at f (/app/a.js:1:2)";
    expect(frames({ message: "bad", stack })).toHaveLength(1);
  });

  it("never throws on a hostile value", () => {
    const getter = {
      get stack(): string {
        throw new Error("boom");
      },
    };
    for (const value of [
      getter,
      { stack: "s", message: Object.create(null) as unknown },
      null,
    ]) {
      expect(() => errorFields(value)).not.toThrow();
    }
  });
});
