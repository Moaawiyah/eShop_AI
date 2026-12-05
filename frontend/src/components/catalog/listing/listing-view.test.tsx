import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Breadcrumbs } from "@/components/catalog/breadcrumbs";
import { EMPTY_STATE } from "@/lib/catalog/listing-state";
import { productList } from "@/lib/catalog/test-fixtures";

import { ListingView } from "./listing-view";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

describe("ListingView", () => {
  const route = { type: "category", slug: "laptops-computers" } as const;

  it("lists active filters as removable chips with Clear all", () => {
    render(
      <ListingView
        route={route}
        state={{ ...EMPTY_STATE, brands: ["vexel"], page: 2 }}
        data={productList()}
        heading={<h1>Laptops</h1>}
        breadcrumbs={
          <Breadcrumbs
            path={[{ slug: "laptops-computers", name: "Laptops & Computers" }]}
          />
        }
      />,
    );
    const filters = screen.getByRole("region", { name: "Active filters" });
    expect(
      within(filters).getByRole("link", {
        name: "Remove filter: Brand: Vexel",
      }),
    ).toHaveAttribute("href", "/c/laptops-computers");
    expect(
      within(filters).getByRole("link", { name: "Clear all" }),
    ).toHaveAttribute("href", "/c/laptops-computers");
    expect(
      screen.getByRole("complementary", { name: "Filters" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Products" })).toBeInTheDocument();
  });

  it("omits the chips region without filters", () => {
    render(
      <ListingView
        route={route}
        state={EMPTY_STATE}
        data={productList()}
        heading={<h1>Laptops</h1>}
        breadcrumbs={null}
      />,
    );
    expect(screen.queryByRole("region", { name: "Active filters" })).toBeNull();
  });
});

describe("Breadcrumbs", () => {
  it("builds the trail from the category path; the last item is current", () => {
    render(
      <Breadcrumbs
        path={[
          { slug: "laptops-computers", name: "Laptops & Computers" },
          { slug: "laptops", name: "Laptops" },
        ]}
      />,
    );
    const nav = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(nav).getByRole("link", { name: "Home" })).toHaveAttribute(
      "href",
      "/",
    );
    expect(
      within(nav).getByRole("link", { name: "Laptops & Computers" }),
    ).toHaveAttribute("href", "/c/laptops-computers");
    expect(within(nav).queryByRole("link", { name: "Laptops" })).toBeNull();
    expect(within(nav).getByText("Laptops")).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("links the whole path when a trailing current item is given", () => {
    render(
      <Breadcrumbs
        path={[{ slug: "laptops", name: "Laptops" }]}
        current="Vexel Strider"
      />,
    );
    expect(screen.getByRole("link", { name: "Laptops" })).toBeInTheDocument();
    expect(screen.getByText("Vexel Strider")).toHaveAttribute(
      "aria-current",
      "page",
    );
  });
});
