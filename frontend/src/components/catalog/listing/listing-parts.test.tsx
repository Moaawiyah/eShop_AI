import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { EMPTY_STATE } from "@/lib/catalog/listing-state";
import { pagination, product, productList } from "@/lib/catalog/test-fixtures";

import { ListingInvalid } from "./listing-invalid";
import { ListingResults } from "./listing-results";
import { ListingSkeleton } from "./listing-skeleton";
import { Pagination, pageWindow } from "./pagination";
import { ResultSummary, resultSummaryText } from "./result-summary";
import { SortSelect } from "./sort-select";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

beforeEach(() => push.mockClear());

const href = (page: number) => `/search?q=tv&page=${page}`;

describe("Pagination", () => {
  it("is a labelled nav with the current page marked", () => {
    render(<Pagination page={3} totalPages={10} hrefFor={href} />);
    const nav = screen.getByRole("navigation", { name: "Pagination" });
    expect(within(nav).getByRole("link", { name: "Page 3" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(
      within(nav).getByRole("link", { name: "Page 2" }),
    ).not.toHaveAttribute("aria-current");
    expect(within(nav).getByRole("link", { name: "Previous" })).toHaveAttribute(
      "href",
      "/search?q=tv&page=2",
    );
    expect(within(nav).getByRole("link", { name: "Next" })).toHaveAttribute(
      "href",
      "/search?q=tv&page=4",
    );
  });

  it("hides Previous on the first page and Next on the last", () => {
    const { rerender } = render(
      <Pagination page={1} totalPages={3} hrefFor={href} />,
    );
    expect(screen.queryByRole("link", { name: "Previous" })).toBeNull();
    rerender(<Pagination page={3} totalPages={3} hrefFor={href} />);
    expect(screen.queryByRole("link", { name: "Next" })).toBeNull();
  });

  it("renders nothing for a single page", () => {
    render(<Pagination page={1} totalPages={1} hrefFor={href} />);
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("collapses long ranges around the current page", () => {
    expect(pageWindow(1, 3)).toEqual([1, 2, 3]);
    expect(pageWindow(5, 20)).toEqual([1, "gap", 4, 5, 6, "gap", 20]);
    expect(pageWindow(2, 20)).toEqual([1, 2, 3, "gap", 20]);
  });
});

describe("result summary and the search cap", () => {
  it("shows exact counts when the total is exact", () => {
    expect(
      resultSummaryText(pagination({ total_items: 57, total_pages: 5 })),
    ).toBe("57 products · showing 1–12");
    expect(
      resultSummaryText(
        pagination({ total_items: 57, page: 5, total_pages: 5 }),
      ),
    ).toBe("57 products · showing 49–57");
    expect(resultSummaryText(pagination({ total_items: 1 }))).toBe("1 product");
    expect(resultSummaryText(pagination({ total_items: 0 }))).toBe(
      "0 products",
    );
  });

  it("never presents a capped total as exact", () => {
    const capped = pagination({
      total_items: 10000,
      total_pages: 834,
      total_items_capped: true,
    });
    render(<ResultSummary pagination={capped} />);
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent(
      "Showing the 10,000 most relevant results",
    );
    expect(status).not.toHaveTextContent(/10,000 products/);
    expect(status).toHaveTextContent("narrow the results");
  });
});

describe("ListingResults states", () => {
  const route = { type: "search" } as const;
  const state = { ...EMPTY_STATE, q: "tv" };

  it("renders the grid with pagination when there are results", () => {
    render(
      <ListingResults
        route={route}
        state={state}
        data={productList({
          items: [product(), product({ slug: "b", name: "Other" })],
          pagination: pagination({ total_items: 24, total_pages: 2 }),
        })}
        clearAllHref="/search?q=tv"
      />,
    );
    expect(screen.getAllByRole("listitem").length).toBeGreaterThan(2);
    expect(
      screen.getByRole("navigation", { name: "Pagination" }),
    ).toBeInTheDocument();
  });

  it("offers Clear all filters when filters leave no match", () => {
    render(
      <ListingResults
        route={route}
        state={{ ...state, brands: ["vexel"] }}
        data={productList({
          items: [],
          pagination: pagination({ total_items: 0, total_pages: 0 }),
        })}
        clearAllHref="/search?q=tv"
      />,
    );
    expect(
      screen.getByRole("heading", { name: "No products match your filters" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Clear all filters" }),
    ).toHaveAttribute("href", "/search?q=tv");
  });

  it("explains an empty search and escapes the query", () => {
    render(
      <ListingResults
        route={route}
        state={{ ...state, q: "<img src=x onerror=alert(1)>" }}
        data={productList({
          items: [],
          pagination: pagination({ total_items: 0, total_pages: 0 }),
        })}
        clearAllHref="/search"
      />,
    );
    expect(
      screen.getByRole("heading", { name: /No products match/ }),
    ).toHaveTextContent("<img src=x onerror=alert(1)>");
    expect(document.querySelector("img")).toBeNull();
  });

  it("recovers from an out-of-range page", () => {
    render(
      <ListingResults
        route={route}
        state={{ ...state, page: 9 }}
        data={productList({
          items: [],
          pagination: pagination({ page: 9, total_items: 5, total_pages: 1 }),
        })}
        clearAllHref="/search?q=tv"
      />,
    );
    expect(
      screen.getByRole("link", { name: "Go to the first page" }),
    ).toHaveAttribute("href", "/search?q=tv");
  });
});

describe("error and loading states", () => {
  it("shows a friendly, announced message for invalid filters", () => {
    render(<ListingInvalid clearAllHref="/c/laptops" />);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Those filters can't be applied",
    );
    expect(
      screen.getByRole("link", { name: "Clear all filters" }),
    ).toHaveAttribute("href", "/c/laptops");
  });

  it("explains invalid search input without internal details", () => {
    render(<ListingInvalid searchHint clearAllHref="/search?q=a" />);
    expect(screen.getByRole("alert")).toHaveTextContent("two letters");
    expect(
      screen.getByRole("link", { name: "Start a new search" }),
    ).toHaveAttribute("href", "/search");
  });

  it("announces loading", () => {
    render(<ListingSkeleton />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading products");
  });
});

describe("SortSelect", () => {
  const route = { type: "search" } as const;

  it("offers relevance only with a search query", () => {
    const { rerender } = render(
      <SortSelect route={route} state={{ ...EMPTY_STATE, q: "tv" }} />,
    );
    expect(
      screen.getByRole("option", { name: "Relevance" }),
    ).toBeInTheDocument();
    rerender(
      <SortSelect
        route={{ type: "category", slug: "x" }}
        state={EMPTY_STATE}
      />,
    );
    expect(screen.queryByRole("option", { name: "Relevance" })).toBeNull();
  });

  it("changes the sort in the URL and resets the page", async () => {
    const user = userEvent.setup();
    render(
      <SortSelect route={route} state={{ ...EMPTY_STATE, q: "tv", page: 3 }} />,
    );
    expect(screen.getByLabelText("Sort by")).toHaveValue("relevance");
    await user.selectOptions(screen.getByLabelText("Sort by"), "price_asc");
    expect(push).toHaveBeenCalledWith("/search?q=tv&sort=price_asc", {
      scroll: false,
    });
  });
});
