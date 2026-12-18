import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { product } from "@/lib/catalog/test-fixtures";

import { ProductGrid } from "./product-grid";

function loading(container: HTMLElement): (string | null)[] {
  return [...container.querySelectorAll("img")].map((img) =>
    img.getAttribute("loading"),
  );
}

describe("ProductGrid eager images (LCP, SHOP-081)", () => {
  const products = [1, 2, 3, 4].map((n) =>
    product({ product_id: n, slug: `item-${n}`, name: `Item ${n}` }),
  );

  it("loads only the requested leading cards eagerly", () => {
    const { container } = render(
      <ProductGrid products={products} label="Products" eagerImages={2} />,
    );
    const modes = loading(container);
    expect(modes[0]).not.toBe("lazy");
    expect(modes[1]).not.toBe("lazy");
    expect(modes.slice(2)).toEqual(["lazy", "lazy"]);
  });

  it("keeps every image lazy by default", () => {
    const { container } = render(
      <ProductGrid products={products} label="Products" />,
    );
    expect(loading(container)).toEqual(["lazy", "lazy", "lazy", "lazy"]);
  });
});
