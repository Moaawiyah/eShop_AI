import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";

import {
  addAttribute,
  blankAttribute,
  moveAttribute,
  removeAttribute,
  toDrafts,
  toPayload,
  updateAttribute,
  validateAttributes,
} from "./attribute-editor";
import { attr, product, sampleTree } from "./catalog-test-support";
import {
  ancestorsOf,
  categoryOptions,
  effectiveAttributes,
  findCategory,
  moveTargets,
  siblingsOf,
} from "./catalog-tree";
import { adminErrorMessage, isStaleRecord } from "./messages";
import {
  emptyProductForm,
  specsPayload,
  toCreate,
  toUpdate,
  validateProduct,
  valuesFromProduct,
} from "./product-form";
import {
  parseProductQuery,
  productListHref,
  serializeProductQuery,
  toProductApiQuery,
} from "./product-query";

describe("product list query (URL round trip)", () => {
  it("parses, serializes and parses again to the same query", () => {
    const query = parseProductQuery({
      q: " laptop ",
      status: "draft",
      category_id: "2",
      brand: "acme",
      page: "3",
    });
    expect(query).toEqual({
      q: "laptop",
      status: "draft",
      categoryId: 2,
      brand: "acme",
      page: 3,
    });
    const search = serializeProductQuery(query);
    expect(Object.fromEntries(new URLSearchParams(search))).toEqual({
      q: "laptop",
      status: "draft",
      category_id: "2",
      brand: "acme",
      page: "3",
    });
    expect(
      parseProductQuery(Object.fromEntries(new URLSearchParams(search))),
    ).toEqual(query);
  });

  it("drops invalid values and omits empty filters and page 1", () => {
    const query = parseProductQuery({
      status: "deleted",
      category_id: "abc",
      page: "0",
      q: "  ",
    });
    expect(query).toEqual({ page: 1 });
    expect(serializeProductQuery(query)).toBe("");
    expect(productListHref(query)).toBe("/admin/products");
    expect(productListHref({ page: 2, status: "active" })).toBe(
      "/admin/products?status=active&page=2",
    );
  });

  it("maps to the API query with a fixed page size", () => {
    expect(toProductApiQuery({ page: 2, categoryId: 4 })).toMatchObject({
      page: 2,
      category_id: 4,
      page_size: 20,
    });
  });
});

describe("category tree helpers", () => {
  const tree = sampleTree();

  it("excludes self, descendants and archived categories from move targets", () => {
    const laptops = findCategory(tree, 2)!;
    const ids = moveTargets(tree, laptops).map((c) => c.id);
    expect(ids).toEqual([1, 4]); // not 2, not its child 3, not archived 5
  });

  it("finds ancestors and siblings", () => {
    expect(ancestorsOf(tree, 3).map((c) => c.id)).toEqual([1, 2]);
    expect(siblingsOf(tree, findCategory(tree, 4)!).map((c) => c.id)).toEqual([
      2, 4,
    ]);
    expect(siblingsOf(tree, findCategory(tree, 1)!).map((c) => c.id)).toEqual([
      1, 5,
    ]);
  });

  it("includes inherited attributes, ancestors first", () => {
    const keys = effectiveAttributes(tree, 3).map((a) => [
      a.key,
      a.inheritedFrom,
    ]);
    expect(keys).toEqual([
      ["brand_line", "Electronics"],
      ["ram_gb", "Laptops"],
      ["touch", "Laptops"],
      ["refresh_hz", null],
    ]);
    expect(effectiveAttributes(tree, 999)).toEqual([]);
  });

  it("offers only non-archived categories as product categories", () => {
    expect(categoryOptions(tree).map((o) => o.value)).toEqual([
      "1",
      "2",
      "3",
      "4",
    ]);
  });
});

describe("product form conversion and validation", () => {
  const attributes = effectiveAttributes(sampleTree(), 2);
  const valid = {
    ...emptyProductForm(),
    sku: " LAP-9 ",
    slug: "lap-9",
    name: "Laptop",
    brand: "Acme",
    categoryId: "2",
    price: "1499.99",
    listPrice: "",
    specs: { ram_gb: "16", touch: "false", stray: "x" },
  };

  it("accepts valid values and converts dollars to exact cents", () => {
    expect(
      validateProduct(valid, attributes, {
        creating: true,
        requireSpecs: false,
      }),
    ).toEqual({});
    const body = toCreate(valid, attributes);
    expect(body.sku).toBe("LAP-9");
    expect(body.price_cents).toBe(149999);
    expect(body.list_price_cents).toBeNull();
    // Only the schema's attributes, typed; the stray key is dropped.
    expect(body.specifications).toEqual({ ram_gb: 16, touch: false });
  });

  it("rejects bad prices, slug and missing fields", () => {
    for (const price of ["", "1e3", "-5", "1.234", "0", "1000000.01"]) {
      const errors = validateProduct({ ...valid, price }, attributes, {
        creating: true,
        requireSpecs: false,
      });
      expect(errors.price, price).toBeTruthy();
    }
    const errors = validateProduct(
      {
        ...valid,
        sku: "",
        slug: "Bad Slug",
        name: " ",
        brand: "",
        categoryId: "",
        listPrice: "x",
      },
      attributes,
      { creating: true, requireSpecs: false },
    );
    expect(Object.keys(errors).sort()).toEqual([
      "brand",
      "categoryId",
      "listPrice",
      "name",
      "sku",
      "slug",
    ]);
  });

  it("rejects a SKU the backend would refuse (lowercase, spaces, too long)", () => {
    for (const sku of ["lap-1", "LAP 1", "LAP--1", `A${"B".repeat(40)}`]) {
      const errors = validateProduct({ ...valid, sku }, attributes, {
        creating: true,
        requireSpecs: false,
      });
      expect(errors.sku, sku).toBe(
        "Use uppercase letters, digits and single hyphens (up to 40).",
      );
    }
  });

  it("requires required specs only when asked, and checks types", () => {
    const empty = { ...valid, specs: {} };
    expect(
      validateProduct(empty, attributes, {
        creating: true,
        requireSpecs: false,
      }),
    ).toEqual({});
    expect(
      validateProduct(empty, attributes, {
        creating: true,
        requireSpecs: true,
      }),
    ).toEqual({
      "spec.ram_gb": "Required.",
    });
    const bad = { ...valid, specs: { ram_gb: "lots" } };
    expect(
      validateProduct(bad, attributes, { creating: true, requireSpecs: false })[
        "spec.ram_gb"
      ],
    ).toBeTruthy();
  });

  it("validates images and defaults the license", () => {
    const withImage = (url: string) => ({
      ...valid,
      images: [{ url, alt_text: "Front", attribution: "Me", license: "" }],
    });
    expect(
      validateProduct(withImage("http://x.test/a.png"), attributes, {
        creating: true,
        requireSpecs: false,
      })["image.0.url"],
    ).toBeTruthy();
    expect(
      validateProduct(withImage("/demo/a.png"), attributes, {
        creating: true,
        requireSpecs: false,
      }),
    ).toEqual({});
    const partial = {
      ...valid,
      images: [
        { url: "/demo/a.png", alt_text: "", attribution: "", license: "" },
      ],
    };
    expect(
      Object.keys(
        validateProduct(partial, attributes, {
          creating: true,
          requireSpecs: false,
        }),
      ),
    ).toEqual(["image.0.alt_text", "image.0.attribution"]);
    expect(toCreate(withImage("/demo/a.png"), attributes).images).toEqual([
      {
        url: "/demo/a.png",
        alt_text: "Front",
        attribution: "Me",
        license: "Unspecified",
      },
    ]);
  });

  it("builds an update with the version it was read with and round-trips values", () => {
    const existing = product({ list_price_cents: 169999 });
    const values = valuesFromProduct(existing);
    expect(values.price).toBe("1499.99");
    expect(values.listPrice).toBe("1699.99");
    expect(values.specs).toEqual({ ram_gb: "16", touch: "true" });
    const body = toUpdate(values, attributes, existing.updated_at);
    expect(body.updated_at).toBe("2026-12-02T09:00:00Z");
    expect(body.price_cents).toBe(149999);
    expect(body.list_price_cents).toBe(169999);
    expect(specsPayload(values, attributes)).toEqual({
      ram_gb: 16,
      touch: true,
    });
  });
});

describe("attribute editor operations", () => {
  const list = toDrafts([attr("a"), attr("b", { unit: "GB" }), attr("c")]);

  it("adds, removes, updates and reorders without mutating", () => {
    expect(addAttribute(list)).toHaveLength(4);
    expect(addAttribute(list)[3]).toEqual(blankAttribute());
    expect(list).toHaveLength(3);
    expect(removeAttribute(list, 1).map((a) => a.key)).toEqual(["a", "c"]);
    expect(updateAttribute(list, 0, { required: true })[0]?.required).toBe(
      true,
    );
    expect(list[0]?.required).toBe(false);
    expect(moveAttribute(list, 2, -1).map((a) => a.key)).toEqual([
      "a",
      "c",
      "b",
    ]);
    expect(moveAttribute(list, 0, 1).map((a) => a.key)).toEqual([
      "b",
      "a",
      "c",
    ]);
    expect(moveAttribute(list, 0, -1).map((a) => a.key)).toEqual([
      "a",
      "b",
      "c",
    ]);
    expect(moveAttribute(list, 2, 1).map((a) => a.key)).toEqual([
      "a",
      "b",
      "c",
    ]);
  });

  it("validates keys, names and duplicates", () => {
    const errors = validateAttributes([
      { ...blankAttribute(), key: "Bad Key", name: "" },
      { ...blankAttribute(), key: "ok", name: "Ok" },
      { ...blankAttribute(), key: "ok", name: "Again" },
    ]);
    expect(Object.keys(errors).sort()).toEqual(["0.key", "0.name", "2.key"]);
    expect(validateAttributes(list)).toEqual({});
  });

  it("builds the full replacement payload in order with null units", () => {
    const payload = toPayload(list);
    expect(payload.map((a) => a.key)).toEqual(["a", "b", "c"]);
    expect(payload[0]?.unit).toBeNull();
    expect(payload[1]?.unit).toBe("GB");
  });
});

describe("admin error messages", () => {
  const problem = (status: number, code: string) =>
    new ApiError({
      status,
      code,
      title: "<script>x</script>",
      detail: "<b>raw</b>",
    });

  it("maps every catalog code to a fixed message, never server text", () => {
    const codes = [
      "stale_record",
      "slug_taken",
      "sku_taken",
      "invalid_status_transition",
      "activation_blocked",
      "category_cycle",
      "category_depth_exceeded",
      "category_archived",
      "category_has_active_products",
      "category_has_active_children",
      "attribute_in_use",
      "schema_conflict",
      "invalid_catalog_data",
      "product_not_found",
      "category_not_found",
    ];
    const seen = new Set<string>();
    for (const code of codes) {
      const message = adminErrorMessage(
        problem(code.includes("not_found") ? 404 : 409, code),
      );
      expect(message, code).not.toMatch(/<|raw/);
      seen.add(message);
    }
    expect(seen.size).toBe(codes.length);
  });

  it("detects a stale record", () => {
    expect(isStaleRecord(problem(409, "stale_record"))).toBe(true);
    expect(isStaleRecord(problem(409, "slug_taken"))).toBe(false);
    expect(isStaleRecord(new Error("x"))).toBe(false);
  });
});
