import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  EMPTY_STATE,
  type ListingRoute,
  type ListingState,
} from "@/lib/catalog/listing-state";
import { facets } from "@/lib/catalog/test-fixtures";

import { FilterPanel } from "./filter-panel";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const CATEGORY: ListingRoute = { type: "category", slug: "laptops-computers" };

function setup(state: Partial<ListingState> = {}, route = CATEGORY) {
  const user = userEvent.setup();
  render(
    <FilterPanel
      route={route}
      state={{ ...EMPTY_STATE, category: "laptops-computers", ...state }}
      facets={facets()}
    />,
  );
  return user;
}

const brandBox = (name: string) =>
  within(screen.getByRole("group", { name: "Brand" })).getByRole("checkbox", {
    name: new RegExp(name),
  });

const lastUrl = () => push.mock.calls.at(-1)?.[0] as string;

beforeEach(() => push.mockClear());

describe("FilterPanel", () => {
  it("shows facet counts next to every option", () => {
    setup();
    const brand = screen.getByRole("group", { name: "Brand" });
    expect(within(brand).getByLabelText(/Vexel/)).toBeInTheDocument();
    expect(within(brand).getByText("3", { exact: false })).toBeInTheDocument();
  });

  it("selecting a brand updates the URL and resets the page", async () => {
    const user = setup({ page: 4 });
    await user.click(brandBox("Vexel"));
    expect(lastUrl()).toBe("/c/laptops-computers?brand=vexel");
  });

  it("unselecting removes the value; selected options stay checked", async () => {
    const user = setup({ brands: ["vexel"] });
    expect(brandBox("Vexel")).toBeChecked();
    await user.click(brandBox("Vexel"));
    expect(lastUrl()).toBe("/c/laptops-computers");
  });

  it("disables unselected options with no results", () => {
    setup();
    expect(screen.getByRole("checkbox", { name: /Low stock/ })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: /In stock/ })).toBeEnabled();
  });

  it("converts the dollar price range to cents", async () => {
    const user = setup();
    const price = screen.getByRole("group", { name: "Price" });
    await user.type(within(price).getByLabelText(/Min/), "500");
    await user.type(within(price).getByLabelText(/Max/), "1,5");
    await user.click(within(price).getByRole("button", { name: "Apply" }));
    expect(push).not.toHaveBeenCalled();
    expect(within(price).getByRole("alert")).toHaveTextContent(
      "Enter an amount in dollars",
    );

    await user.clear(within(price).getByLabelText(/Max/));
    await user.type(within(price).getByLabelText(/Max/), "1499.99{Enter}");
    expect(lastUrl()).toBe(
      "/c/laptops-computers?price_min_cents=50000&price_max_cents=149999",
    );
  });

  it("rejects a minimum above the maximum", async () => {
    const user = setup();
    const price = screen.getByRole("group", { name: "Price" });
    await user.type(within(price).getByLabelText(/Min/), "900");
    await user.type(within(price).getByLabelText(/Max/), "100");
    await user.click(within(price).getByRole("button", { name: "Apply" }));
    expect(push).not.toHaveBeenCalled();
    expect(within(price).getByRole("alert")).toHaveTextContent("minimum");
  });

  it("sets the minimum rating and can return to any rating", async () => {
    const user = setup({ ratingMin: 4 });
    expect(screen.getByRole("radio", { name: /4 stars/ })).toBeChecked();
    await user.click(screen.getByRole("radio", { name: /3 stars/ }));
    expect(lastUrl()).toBe("/c/laptops-computers?rating_min=3");
    await user.click(screen.getByRole("radio", { name: "Any rating" }));
    expect(lastUrl()).toBe("/c/laptops-computers");
  });

  it("filters by text attributes with attr.<key> parameters", async () => {
    const user = setup();
    await user.click(screen.getByRole("checkbox", { name: /Lumora L5/ }));
    expect(lastUrl()).toBe("/c/laptops-computers?attr.cpu=Lumora+L5");
  });

  it("filters by numeric attributes with min and max", async () => {
    const user = setup();
    const memory = screen.getByRole("group", { name: "Memory" });
    await user.type(within(memory).getByLabelText(/Min/), "8");
    await user.type(within(memory).getByLabelText(/Max/), "32");
    await user.click(within(memory).getByRole("button", { name: "Apply" }));
    expect(lastUrl()).toBe(
      "/c/laptops-computers?attr.ram_gb.min=8&attr.ram_gb.max=32",
    );
  });

  it("rejects a non-numeric attribute bound", async () => {
    const user = setup();
    const memory = screen.getByRole("group", { name: "Memory" });
    await user.type(within(memory).getByLabelText(/Min/), "lots");
    await user.click(within(memory).getByRole("button", { name: "Apply" }));
    expect(push).not.toHaveBeenCalled();
    expect(within(memory).getByRole("alert")).toHaveTextContent(
      "Enter a number",
    );
  });

  it("links subcategories on a category route, keeping the filters", () => {
    setup({ brands: ["vexel"] });
    expect(screen.getByRole("link", { name: /Laptops/ })).toHaveAttribute(
      "href",
      "/c/laptops?brand=vexel",
    );
  });

  it("sets the category parameter from the search route", () => {
    setup(
      { q: "pro", attrs: { cpu: { values: ["x"], min: null, max: null } } },
      {
        type: "search",
      },
    );
    expect(screen.getByRole("link", { name: /Laptops/ })).toHaveAttribute(
      "href",
      "/search?q=pro&category=laptops",
    );
  });
});
