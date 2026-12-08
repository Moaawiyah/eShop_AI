import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CompareProvider } from "@/components/compare/compare-provider";
import { ApiError } from "@/lib/api/errors";
import { detail } from "@/lib/catalog/test-fixtures";

import ComparePage from "./(storefront)/compare/page";
import ProductPage from "./(storefront)/p/[slug]/page";

const fetchProduct = vi.fn();
vi.mock("@/lib/catalog/server", () => ({
  fetchProduct: (slug: string) => fetchProduct(slug),
}));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
  usePathname: () => "/",
  useRouter: () => ({ refresh: () => undefined }),
}));

const notFoundError = () =>
  new ApiError({
    status: 404,
    code: "product_not_found",
    title: "t",
    detail: "d",
  });

beforeEach(() => {
  fetchProduct.mockReset();
  window.sessionStorage.clear();
});

async function renderCompare(products: string | undefined) {
  const ui = await ComparePage({ searchParams: Promise.resolve({ products }) });
  return render(<CompareProvider>{ui}</CompareProvider>);
}

describe("/p/[slug]", () => {
  it("renders the product from the API", async () => {
    fetchProduct.mockResolvedValue(detail());
    const ui = await ProductPage({
      params: Promise.resolve({ slug: "vexel-strider-15-gaming-laptop" }),
    });
    render(<CompareProvider>{ui}</CompareProvider>);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Vexel Strider",
    );
    expect(fetchProduct).toHaveBeenCalledWith("vexel-strider-15-gaming-laptop");
  });

  it("is not found for an unknown product", async () => {
    fetchProduct.mockRejectedValue(notFoundError());
    await expect(
      ProductPage({ params: Promise.resolve({ slug: "nope" }) }),
    ).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it("never calls the API for invalid slugs (dot segments, encodings, case)", async () => {
    for (const slug of ["..", ".", "%2e%2e", "Vexel", "a/b", "a b", ""]) {
      await expect(
        ProductPage({ params: Promise.resolve({ slug }) }),
      ).rejects.toThrow("NEXT_NOT_FOUND");
    }
    expect(fetchProduct).not.toHaveBeenCalled();
  });

  it("lets unexpected API failures reach the error boundary", async () => {
    fetchProduct.mockRejectedValue(
      new ApiError({ status: 500, code: "x", title: "t", detail: "d" }),
    );
    await expect(
      ProductPage({ params: Promise.resolve({ slug: "ok-slug" }) }),
    ).rejects.toMatchObject({ status: 500 });
  });
});

describe("/compare", () => {
  it("loads products through the detail endpoint and shows the table", async () => {
    fetchProduct.mockImplementation(async (slug: string) =>
      detail({ slug, name: `Laptop ${slug}` }),
    );
    await renderCompare("a,b");
    expect(fetchProduct).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Laptop a" })).toHaveAttribute(
      "href",
      "/p/a",
    );
  });

  it("explains an empty comparison", async () => {
    await renderCompare(undefined);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Nothing to compare yet",
    );
    expect(fetchProduct).not.toHaveBeenCalled();
  });

  it("rejects invalid or malicious slugs before any API call", async () => {
    for (const products of ["..", "a,..", "%2e%2e", ".", "A,B", "a/../b"]) {
      const { unmount } = await renderCompare(products);
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This comparison link is not valid",
      );
      unmount();
    }
    expect(fetchProduct).not.toHaveBeenCalled();
  });

  it("rejects more than four products", async () => {
    await renderCompare("a,b,c,d,e");
    expect(screen.getByRole("alert")).toHaveTextContent("at most 4");
    expect(fetchProduct).not.toHaveBeenCalled();
  });

  it("rejects products from different top-level categories", async () => {
    fetchProduct.mockImplementation(async (slug: string) =>
      slug === "x"
        ? detail({ slug, category_path: [{ slug: "audio", name: "Audio" }] })
        : detail({ slug }),
    );
    await renderCompare("a,x");
    expect(screen.getByRole("alert")).toHaveTextContent(
      "These products cannot be compared",
    );
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows a clear message when a product no longer exists", async () => {
    fetchProduct.mockImplementation(async (slug: string) => {
      if (slug === "gone") throw notFoundError();
      return detail({ slug });
    });
    await renderCompare("a,gone");
    expect(screen.getByRole("alert")).toHaveTextContent("could not be found");
  });
});
