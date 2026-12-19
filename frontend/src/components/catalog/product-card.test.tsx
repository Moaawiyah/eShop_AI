import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CompareProvider } from "@/components/compare/compare-provider";
import { product } from "@/lib/catalog/test-fixtures";

import { discountPercent } from "./price";
import { safeImageSrc } from "./product-image";
import { ProductCard } from "./product-card";

describe("ProductCard compare toggle (WCAG 2.5.3 label in name)", () => {
  it("has an accessible name that starts with its visible text", () => {
    render(
      <CompareProvider>
        <ProductCard
          product={product()}
          topCategory={{ slug: "laptops-computers", name: "Laptops" }}
        />
      </CompareProvider>,
    );
    const button = screen.getByRole("button", {
      name: "Add to compare Vexel Strider 15 Gaming Laptop",
    });
    expect(button).not.toHaveAttribute("aria-label");
    expect(button).toHaveTextContent(/^Add to compare/);
  });
});

describe("ProductCard", () => {
  it("shows brand, name link, price, rating and availability text", () => {
    render(<ProductCard product={product()} />);

    expect(screen.getByText("Vexel")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Vexel Strider 15 Gaming Laptop" }),
    ).toHaveAttribute("href", "/p/vexel-strider-15-gaming-laptop");
    expect(screen.getByText("$1,499.99")).toBeInTheDocument();
    expect(screen.getByText("In stock")).toBeInTheDocument();
    expect(
      screen.getByText("Rated 4.0 out of 5 from 3 reviews"),
    ).toBeInTheDocument();
    expect(screen.getByRole("img")).toHaveAttribute(
      "alt",
      "Vexel Strider 15 Gaming Laptop",
    );
  });

  it("strikes through the list price only when it is higher", () => {
    const { container, rerender } = render(<ProductCard product={product()} />);
    expect(container.querySelector("del")).toHaveTextContent("$1,649.99");

    rerender(<ProductCard product={product({ list_price_cents: 149999 })} />);
    expect(container.querySelector("del")).toBeNull();
    rerender(<ProductCard product={product({ list_price_cents: 100000 })} />);
    expect(container.querySelector("del")).toBeNull();
    rerender(<ProductCard product={product({ list_price_cents: null })} />);
    expect(container.querySelector("del")).toBeNull();
  });

  it("shows availability categories as text and never a stock count (AC-029)", () => {
    const labels = {
      in_stock: "In stock",
      low_stock: "Low stock",
      out_of_stock: "Out of stock",
    } as const;
    for (const [availability, label] of Object.entries(labels)) {
      const { container, unmount } = render(
        <ProductCard
          product={{
            ...product(),
            availability: availability as keyof typeof labels,
            // A backend regression must still not leak through the card.
            ...({ stock_quantity: 4321 } as object),
          }}
        />,
      );
      expect(screen.getByText(label)).toBeInTheDocument();
      expect(container.textContent).not.toContain("4321");
      unmount();
    }
  });

  it("handles a product without reviews or image", () => {
    render(
      <ProductCard
        product={product({ rating: { average: null, count: 0 }, image: null })}
      />,
    );
    expect(screen.getByText("No reviews yet")).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: "No image available" }),
    ).toBeInTheDocument();
  });

  it("output-encodes product names instead of rendering markup", () => {
    const { container } = render(
      <ProductCard
        product={product({ name: "<b>Bold</b> <script>x</script>" })}
      />,
    );
    expect(container.querySelector("b, script")).toBeNull();
    expect(screen.getByRole("link")).toHaveTextContent("<b>Bold</b>");
  });
});

describe("safeImageSrc", () => {
  it("accepts same-origin paths only", () => {
    expect(safeImageSrc("/demo/a.svg")).toBe("/demo/a.svg");
    for (const url of [
      "https://evil.example/a.png",
      "//evil.example/a.png",
      "javascript:alert(1)",
      "/\\evil.example",
      "",
    ]) {
      expect(safeImageSrc(url)).toBeNull();
    }
  });
});

describe("ProductCard image priority (LCP, SHOP-081)", () => {
  it("loads the image eagerly only when asked", () => {
    const withProduct = product();
    const { container, rerender } = render(
      <ProductCard product={withProduct} />,
    );
    const lazy = container.querySelector("img");
    expect(lazy?.getAttribute("loading")).toBe("lazy");
    rerender(<ProductCard product={withProduct} priorityImage />);
    const eager = container.querySelector("img");
    expect(eager?.getAttribute("loading")).not.toBe("lazy");
  });
});

describe("discount", () => {
  it("rounds down and is absent without a real saving", () => {
    expect(discountPercent(13999, 14999)).toBe(6);
    expect(discountPercent(149999, 164999)).toBe(9);
    for (const list of [null, 13999, 10000, 14000]) {
      expect(discountPercent(13999, list)).toBeNull();
    }
  });

  it("labels a discounted card only", () => {
    const { rerender } = render(<ProductCard product={product()} />);
    expect(screen.getByText("Save 9%")).toBeInTheDocument();
    rerender(<ProductCard product={product({ list_price_cents: null })} />);
    expect(screen.queryByText(/^Save/)).toBeNull();
  });
});
