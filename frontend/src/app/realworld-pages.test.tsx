import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CatalogProfileProvider } from "@/components/catalog/profile-context";
import { productList, product } from "@/lib/catalog/test-fixtures";

import HomePage from "./(storefront)/page";
import SearchPage from "./(storefront)/search/page";

type Call = {
  state: Record<string, unknown>;
  size?: number;
  options?: unknown;
};
const calls: Call[] = [];
const fetchListing = vi.fn();
vi.mock("@/lib/catalog/server", () => ({
  fetchListing: (
    state: Record<string, unknown>,
    size?: number,
    options?: unknown,
  ) => {
    calls.push({ state, size, options });
    return fetchListing(state);
  },
  fetchCategoryTree: async () => ({ items: [] }),
  loadTopLevelMap: async () => ({}),
}));
vi.mock("@/lib/assistant/flag", () => ({
  loadAssistantFlag: async () => false,
}));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
  useRouter: () => ({ push: vi.fn() }),
}));

beforeEach(() => {
  calls.length = 0;
  fetchListing.mockReset().mockResolvedValue(productList());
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
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

const home = () =>
  act(async () => {
    render(
      <CatalogProfileProvider
        profile={
          process.env.CATALOG_PROFILE === "realworld"
            ? "realworld"
            : "synthetic"
        }
      >
        <HomePage />
      </CatalogProfileProvider>,
    );
  });

describe("home page by profile", () => {
  it("realworld: Featured, New, Lowest price; featured asks for photographs", async () => {
    vi.stubEnv("CATALOG_PROFILE", "realworld");
    await home();
    const tabs = screen.getAllByRole("tab").map((tab) => tab.textContent);
    expect(tabs).toEqual(["Featured", "New", "Lowest price"]);
    expect(screen.queryByRole("tab", { name: "Top rated" })).toBeNull();
    expect(
      calls.some(
        (c) => (c.options as { hasPhoto?: boolean })?.hasPhoto === true,
      ),
    ).toBe(true);
    expect(calls.some((c) => c.state.sort === "rating")).toBe(false);
    expect(
      screen.getByText(/Real product information from cited sources/),
    ).toBeInTheDocument();
  });

  it("synthetic: New, Top rated, Lowest price, nothing about photographs", async () => {
    vi.stubEnv("CATALOG_PROFILE", "");
    await home();
    const tabs = screen.getAllByRole("tab").map((tab) => tab.textContent);
    expect(tabs).toEqual(["New", "Top rated", "Lowest price"]);
    expect(
      calls.every((c) => !(c.options as { hasPhoto?: boolean })?.hasPhoto),
    ).toBe(true);
  });
});

describe("search page by profile", () => {
  const page = (extra: Record<string, string> = {}) =>
    SearchPage({
      searchParams: Promise.resolve({
        q: "phone",
        rating_min: "4",
        sort: "rating",
        ...extra,
      }),
    });

  it("realworld drops rating_min and sort=rating before calling the API", async () => {
    vi.stubEnv("CATALOG_PROFILE", "realworld");
    render(
      <CatalogProfileProvider profile="realworld">
        {await page()}
      </CatalogProfileProvider>,
    );
    expect(calls[0]?.state).toMatchObject({
      q: "phone",
      ratingMin: null,
      sort: null,
    });
    expect(screen.queryByText(/Rating:/)).toBeNull();
    expect(screen.queryByText("Minimum rating")).toBeNull();
    expect(screen.queryByRole("option", { name: "Top rated" })).toBeNull();
  });

  it("realworld keeps other sorts", async () => {
    vi.stubEnv("CATALOG_PROFILE", "realworld");
    await page({ sort: "price_asc" });
    expect(calls[0]?.state).toMatchObject({ sort: "price_asc" });
  });

  it("synthetic passes them through as today", async () => {
    vi.stubEnv("CATALOG_PROFILE", "");
    render(await page());
    expect(calls[0]?.state).toMatchObject({ ratingMin: 4, sort: "rating" });
    expect(
      screen.getByRole("option", { name: "Top rated" }),
    ).toBeInTheDocument();
    expect(product().slug).toBeTruthy();
  });
});
