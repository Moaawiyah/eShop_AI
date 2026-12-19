import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";

import CategoryPage from "./(storefront)/c/[slug]/page";
import SearchPage from "./(storefront)/search/page";

const fetchListing = vi.fn();
const fetchCategory = vi.fn();
vi.mock("@/lib/catalog/server", () => ({
  fetchListing: (state: unknown) => fetchListing(state),
  fetchCategory: (slug: string) => fetchCategory(slug),
  loadTopLevelMap: async () => new Map(),
}));
vi.mock("@/lib/assistant/flag", () => ({
  loadAssistantFlag: async () => false,
}));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
}));

const failure = (status: number, retryAfterSeconds: number | null = null) =>
  new ApiError({
    status,
    code: "x",
    title: "t",
    detail: "d",
    retryAfterSeconds,
  });

const search = () =>
  SearchPage({ searchParams: Promise.resolve({ q: "laptop" }) });
const category = () =>
  CategoryPage({
    params: Promise.resolve({ slug: "laptops" }),
    searchParams: Promise.resolve({ q: "gaming" }),
  });

beforeEach(() => {
  fetchListing.mockReset();
  fetchCategory.mockReset();
  fetchCategory.mockResolvedValue({ name: "Laptops", path: [] });
});

describe.each([
  ["/search", search, "/search?q=laptop"],
  ["/c/[slug] with a keyword", category, "/c/laptops?q=gaming"],
])("%s", (_name, page, href) => {
  it("tells a limited visitor how long to wait and links back", async () => {
    fetchListing.mockRejectedValue(failure(429, 42));
    render(await page());
    expect(screen.getByRole("alert")).toHaveTextContent("Too many searches");
    expect(screen.getByRole("alert")).toHaveTextContent("42 seconds");
    expect(screen.getByRole("link", { name: "Try again" })).toHaveAttribute(
      "href",
      href,
    );
  });

  it("leaves other failures to the error boundary", async () => {
    fetchListing.mockRejectedValue(failure(503));
    await expect(page()).rejects.toMatchObject({ status: 503 });
  });
});
