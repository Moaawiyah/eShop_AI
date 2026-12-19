import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { product } from "@/lib/catalog/test-fixtures";

import { CategoriesSection, ProductsSection } from "./home-sections";

const TREE = [
  {
    slug: "audio",
    name: "Audio",
    children: [
      { slug: "headphones", name: "Headphones", children: [] },
      { slug: "speakers", name: "Speakers", children: [] },
    ],
  },
];

describe("home sections", () => {
  // jsdom has neither; the tabs measure themselves and honour reduced motion.
  beforeEach(() => {
    vi.stubGlobal("matchMedia", () => ({
      matches: true,
      addEventListener: () => {},
      removeEventListener: () => {},
    }));
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        disconnect() {}
      },
    );
    return () => vi.unstubAllGlobals();
  });

  it("links real categories with their children", () => {
    render(<CategoriesSection categories={TREE} />);
    const link = screen.getByRole("link", { name: /Audio/ });
    expect(link).toHaveAttribute("href", "/c/audio");
    expect(link).toHaveTextContent("Headphones, Speakers");
  });

  it("shows an announced notice when categories fail to load", () => {
    render(<CategoriesSection categories={null} />);
    expect(screen.getByRole("alert")).toHaveTextContent("could not be loaded");
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("shows the empty state for no categories", () => {
    render(<CategoriesSection categories={[]} />);
    expect(screen.getByText("No categories yet.")).toBeInTheDocument();
  });

  it("shows the first view and switches to another without losing it", async () => {
    render(
      <ProductsSection
        views={[
          { value: "newest", label: "New", products: [product()] },
          {
            value: "rating",
            label: "Top rated",
            products: [product({ name: "Best Rated Laptop" })],
          },
        ]}
      />,
    );
    const first = screen.getByRole("list", { name: "New" });
    expect(within(first).getByText("$1,499.99")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Top rated" })).toBeNull();

    await userEvent.click(screen.getByRole("tab", { name: "Top rated" }));

    expect(screen.getByRole("tabpanel", { name: "Top rated" })).toBeVisible();
    expect(screen.getByText("Best Rated Laptop")).toBeVisible();
    expect(screen.queryByRole("list", { name: "New" })).toBeNull();
  });

  it("reports a failed view and an empty view separately", async () => {
    render(
      <ProductsSection
        views={[
          { value: "newest", label: "New", products: null },
          { value: "rating", label: "Top rated", products: [] },
        ]}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("could not be loaded");
    await userEvent.click(screen.getByRole("tab", { name: "Top rated" }));
    expect(screen.getByText("No products yet.")).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("leaves browser shortcuts and vertical scrolling alone in the tabs", () => {
    render(
      <ProductsSection
        views={[
          { value: "newest", label: "New", products: [] },
          { value: "rating", label: "Top rated", products: [] },
        ]}
      />,
    );
    const tab = screen.getByRole("tab", { name: "New" });
    // `fireEvent` returns false when the handler prevented the default action.
    expect(fireEvent.keyDown(tab, { key: "ArrowRight", altKey: true })).toBe(
      true,
    );
    expect(fireEvent.keyDown(tab, { key: "ArrowDown" })).toBe(true);
    expect(tab).toHaveAttribute("aria-selected", "true");
    expect(fireEvent.keyDown(tab, { key: "ArrowRight" })).toBe(false);
    expect(screen.getByRole("tab", { name: "Top rated" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });
});
