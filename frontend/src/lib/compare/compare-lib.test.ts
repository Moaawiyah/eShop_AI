import { describe, expect, it } from "vitest";

import { detail } from "@/lib/catalog/test-fixtures";

import { buildCompareRows } from "./rows";
import {
  MAX_COMPARE,
  canAdd,
  toCompareItem,
  topLevelOf,
  type CompareItem,
} from "./rules";
import { parseStoredItems } from "./storage";
import { checkSameTopLevel, compareHref, parseCompareParam } from "./url";

const item = (slug: string, top = "laptops-computers"): CompareItem => ({
  slug,
  name: `Product ${slug}`,
  topSlug: top,
  topName: top === "laptops-computers" ? "Laptops & Computers" : "Audio",
});

describe("comparison rules (FR-CMP-001, AC-009)", () => {
  it("accepts four products of one top-level category", () => {
    const items: CompareItem[] = [];
    for (const slug of ["a", "b", "c", "d"]) {
      expect(canAdd(items, item(slug))).toEqual({ ok: true });
      items.push(item(slug));
    }
    expect(items).toHaveLength(MAX_COMPARE);
  });

  it("rejects a fifth product with a clear message", () => {
    const items = ["a", "b", "c", "d"].map((s) => item(s));
    const result = canAdd(items, item("e"));
    expect(result).toMatchObject({ ok: false, reason: "full" });
    expect(result.ok === false && result.message).toContain("up to 4 products");
  });

  it("rejects a product from another top-level category", () => {
    const result = canAdd([item("a")], item("x", "audio"));
    expect(result).toMatchObject({ ok: false, reason: "category" });
    expect(result.ok === false && result.message).toContain(
      "Laptops & Computers",
    );
  });

  it("treats an already selected product as fine (toggle removes it)", () => {
    const items = ["a", "b", "c", "d"].map((s) => item(s));
    expect(canAdd(items, item("a"))).toEqual({ ok: true });
  });

  it("derives the top level from the first path element", () => {
    const product = detail();
    expect(topLevelOf(product.category_path)?.slug).toBe("laptops-computers");
    expect(topLevelOf([])).toBeNull();
    expect(toCompareItem(product)).toMatchObject({
      slug: product.slug,
      topSlug: "laptops-computers",
      topName: "Laptops & Computers",
    });
  });
});

describe("comparison URL", () => {
  it("parses, trims and dedupes slugs", () => {
    expect(parseCompareParam(" a , b,a,,c ")).toEqual({
      ok: true,
      slugs: ["a", "b", "c"],
    });
    expect(parseCompareParam(undefined)).toEqual({ ok: true, slugs: [] });
    expect(parseCompareParam(["a", "b"])).toEqual({
      ok: true,
      slugs: ["a", "b"],
    });
  });

  it("rejects more than four products", () => {
    const result = parseCompareParam("a,b,c,d,e");
    expect(result).toMatchObject({ ok: false });
    expect(!result.ok && result.message).toContain("at most 4");
  });

  it("rejects dot segments, encodings, uppercase and odd characters", () => {
    for (const bad of [
      "..",
      ".",
      "a,..",
      "%2e%2e",
      "%2E%2E",
      "../x",
      "a/b",
      "ABC",
      "a b",
      "a_b",
      "é",
      "a;b",
    ]) {
      expect(parseCompareParam(bad)).toMatchObject({ ok: false });
    }
  });

  it("serializes a shareable link", () => {
    expect(compareHref(["a", "b"])).toBe("/compare?products=a,b");
    expect(compareHref([])).toBe("/compare");
    expect(parseCompareParam("a,b")).toEqual({ ok: true, slugs: ["a", "b"] });
  });

  it("detects mixed top-level categories", () => {
    const audio = detail({
      slug: "x",
      category_path: [{ slug: "audio", name: "Audio" }],
    });
    expect(checkSameTopLevel([detail(), detail({ slug: "y" })])).toEqual({
      ok: true,
    });
    expect(checkSameTopLevel([detail(), audio])).toMatchObject({ ok: false });
  });
});

describe("specification alignment", () => {
  const a = detail();
  const b = detail({
    slug: "b",
    specifications: [
      {
        key: "cpu",
        name: "Processor",
        value: "Vexel V9",
        unit: null,
        display: "Vexel V9",
      },
      {
        key: "ram_gb",
        name: "Memory",
        value: 32,
        unit: "GB",
        display: "32 GB",
      },
      {
        key: "weight_kg",
        name: "Weight",
        value: 2.3,
        unit: "kg",
        display: "2.3 kg",
      },
    ],
  });

  it("uses the union of attributes in first-seen category order", () => {
    expect(buildCompareRows([a, b]).map((row) => row.key)).toEqual([
      "ram_gb",
      "cpu",
      "weight_kg",
    ]);
  });

  it("aligns cells by attribute and leaves gaps as null", () => {
    const rows = buildCompareRows([a, b]);
    expect(rows[0]?.cells.map((c) => c?.display)).toEqual(["16 GB", "32 GB"]);
    expect(rows[1]?.cells.map((c) => c?.display)).toEqual([
      "Vexel V9",
      "Vexel V9",
    ]);
    expect(rows[2]?.cells.map((c) => c?.display)).toEqual([
      undefined,
      "2.3 kg",
    ]);
  });

  it("flags rows whose values differ, including a missing value", () => {
    const rows = buildCompareRows([a, b]);
    expect(rows.map((row) => row.differs)).toEqual([true, false, true]);
  });

  it("does not call a value that only one product states a difference", () => {
    const rows = buildCompareRows([a, b], { recordedOnly: true });
    expect(rows.map((row) => row.differs)).toEqual([true, false, false]);
  });

  it("does not flag a single product", () => {
    expect(buildCompareRows([a]).every((row) => !row.differs)).toBe(true);
  });
});

describe("stored comparison", () => {
  it("restores valid items", () => {
    const stored = JSON.stringify([item("a"), item("b")]);
    expect(parseStoredItems(stored)).toEqual([item("a"), item("b")]);
  });

  it("drops invalid, mixed and oversized data", () => {
    expect(parseStoredItems(null)).toEqual([]);
    expect(parseStoredItems("not json")).toEqual([]);
    expect(parseStoredItems('{"a":1}')).toEqual([]);
    expect(parseStoredItems(JSON.stringify([{ slug: 1 }, item("a")]))).toEqual([
      item("a"),
    ]);
    expect(
      parseStoredItems(JSON.stringify([item("a"), item("x", "audio")])),
    ).toEqual([item("a")]);
    const many = ["a", "b", "c", "d", "e", "f"].map((s) => item(s));
    expect(parseStoredItems(JSON.stringify(many))).toHaveLength(MAX_COMPARE);
  });
});
