import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { product } from "@/lib/catalog/test-fixtures";

import { CategoriesSection, NewArrivalsSection } from "./home-sections";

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

  it("renders new arrivals as product cards", () => {
    render(<NewArrivalsSection products={[product()]} />);
    const strip = screen.getByRole("list", { name: "New arrivals" });
    expect(within(strip).getByText("$1,499.99")).toBeInTheDocument();
  });

  it("handles failed and empty new arrivals", () => {
    const { rerender } = render(<NewArrivalsSection products={null} />);
    expect(screen.getByRole("alert")).toBeInTheDocument();
    rerender(<NewArrivalsSection products={[]} />);
    expect(screen.getByText("No products yet.")).toBeInTheDocument();
  });
});
