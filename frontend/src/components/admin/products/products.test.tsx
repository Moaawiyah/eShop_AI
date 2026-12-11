import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import { product, sampleTree } from "@/lib/admin/catalog-test-support";
import type { AdminProductList } from "@/lib/api/models";

import { ProductEditor } from "./product-editor";
import { ProductForm } from "./product-form";
import { ProductsView } from "./products-view";

const router = { push: vi.fn(), refresh: vi.fn() };
const api = vi.hoisted(() => ({
  createProduct: vi.fn(),
  updateProduct: vi.fn(),
  setStatus: vi.fn(),
  getProduct: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/admin/api", () => ({ catalogApi: api }));

beforeEach(() => vi.clearAllMocks());

const problem = (status: number, code: string) =>
  new ApiError({ status, code, title: "T", detail: "<i>server text</i>" });
const ok = <T,>(data: T) => ({ ok: true as const, data });
const list = (
  items: AdminProductList["items"],
  pages = 1,
): AdminProductList => ({
  items,
  pagination: {
    page: 1,
    page_size: 20,
    total_items: items.length,
    total_pages: pages,
  },
});
const categories = ok({ items: sampleTree() });
const brands = ok([{ slug: "acme", name: "Acme" }]);
const summary = (() => {
  const {
    id,
    sku,
    slug,
    name,
    brand,
    category_id,
    category_name,
    price_cents,
    status,
    updated_at,
  } = product();
  return {
    id,
    sku,
    slug,
    name,
    brand,
    category_id,
    category_name,
    price_cents,
    status,
    updated_at,
  };
})();

describe("ProductsView", () => {
  const view = (over: Partial<Parameters<typeof ProductsView>[0]> = {}) =>
    render(
      <ProductsView
        query={{ page: 1 }}
        products={ok(list([summary]))}
        categories={categories}
        brands={brands}
        canWrite
        {...over}
      />,
    );

  it("lists products with status badge, formatted price and escaped text", () => {
    view();
    const row = screen.getByRole("row", { name: /Laptop/ });
    expect(within(row).getByText("$1,499.99")).toBeInTheDocument();
    expect(within(row).getByText("Draft")).toBeInTheDocument();
    expect(within(row).getByRole("link")).toHaveAttribute(
      "href",
      "/admin/products/7",
    );
    expect(within(row).getByRole("link")).toHaveTextContent(
      "Laptop <b>One</b>",
    );
    expect(
      screen.getByRole("link", { name: "New product" }),
    ).toBeInTheDocument();
  });

  it("hides write actions without catalog.write", () => {
    view({ canWrite: false });
    expect(screen.queryByRole("link", { name: "New product" })).toBeNull();
  });

  it("pushes the filters to the URL on submit and keeps them as defaults", async () => {
    const user = userEvent.setup();
    view({
      query: {
        page: 4,
        q: "lap",
        status: "draft",
        categoryId: 2,
        brand: "acme",
      },
    });
    expect(screen.getByLabelText("Search")).toHaveValue("lap");
    expect(screen.getByLabelText("Status")).toHaveValue("draft");
    expect(screen.getByLabelText("Category")).toHaveValue("2");
    expect(screen.getByLabelText("Brand")).toHaveValue("acme");
    await user.clear(screen.getByLabelText("Search"));
    await user.type(screen.getByLabelText("Search"), "phone");
    await user.selectOptions(screen.getByLabelText("Status"), "active");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(router.push).toHaveBeenCalledWith(
      "/admin/products?q=phone&status=active&category_id=2&brand=acme",
    );
  });

  it("shows empty, filtered-empty and error states", () => {
    const { unmount } = view({ products: ok(list([])) });
    expect(screen.getByText("No products yet")).toBeInTheDocument();
    unmount();
    const second = view({
      products: ok(list([])),
      query: { page: 1, q: "zzz" },
    });
    expect(screen.getByText("No products match")).toBeInTheDocument();
    second.unmount();
    view({ products: { ok: false, message: "Down.", correlationId: "abc-1" } });
    expect(screen.getByRole("alert")).toHaveTextContent("Down.");
    expect(screen.getByText("abc-1")).toBeInTheDocument();
  });

  it("links pagination with the filters kept", () => {
    view({
      query: { page: 1, status: "draft" },
      products: ok(list([summary], 3)),
    });
    expect(screen.getByRole("link", { name: /Next/ })).toHaveAttribute(
      "href",
      "/admin/products?status=draft&page=2",
    );
  });
});

describe("ProductForm", () => {
  const form = (over: Partial<Parameters<typeof ProductForm>[0]> = {}) => {
    const onSaved = vi.fn();
    render(
      <ProductForm
        product={null}
        categories={sampleTree()}
        brands={[{ slug: "acme", name: "Acme" }]}
        onSaved={onSaved}
        {...over}
      />,
    );
    return onSaved;
  };

  it("generates specification fields from the category and its ancestors", async () => {
    const user = userEvent.setup();
    form();
    expect(
      screen.getByText("This category defines no specifications."),
    ).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Category"), "3");
    expect(screen.getByLabelText("RAM_GB (GB) (required)")).toHaveAttribute(
      "inputmode",
      "decimal",
    );
    expect(screen.getByLabelText("REFRESH_HZ (Hz)")).toBeInTheDocument();
    expect(screen.getByLabelText("BRAND_LINE")).toBeInTheDocument();
    expect(screen.getByLabelText("TOUCH").tagName).toBe("SELECT");
    expect(screen.getAllByText(/Inherited from/).length).toBe(3);
  });

  it("shows validation errors and sends nothing", async () => {
    const user = userEvent.setup();
    form();
    await user.type(screen.getByLabelText("Price"), "1e3");
    await user.click(
      screen.getByRole("button", { name: "Create draft product" }),
    );
    expect(api.createProduct).not.toHaveBeenCalled();
    expect(screen.getByText(/Enter a price like 19.99/)).toBeInTheDocument();
    expect(
      screen.getByText("Please fix the highlighted fields."),
    ).toBeInTheDocument();
  });

  it("creates a draft with integer cents and typed specs", async () => {
    const user = userEvent.setup();
    api.createProduct.mockResolvedValue(product());
    const onSaved = form();
    await user.type(screen.getByLabelText("SKU"), "LAP-1");
    await user.type(screen.getByLabelText("Slug"), "lap-1");
    await user.type(screen.getByLabelText("Name"), "Laptop");
    await user.type(screen.getByLabelText("Brand"), "Acme");
    await user.selectOptions(screen.getByLabelText("Category"), "2");
    await user.type(screen.getByLabelText("Price"), "1499.99");
    await user.type(screen.getByLabelText(/RAM_GB/), "16");
    await user.click(screen.getByRole("button", { name: "Add image" }));
    await user.type(screen.getByLabelText("Image URL"), "/demo/a.svg");
    await user.type(screen.getByLabelText("Alt text"), "Front view");
    await user.type(screen.getByLabelText("Attribution"), "Demo");
    await user.click(
      screen.getByRole("button", { name: "Create draft product" }),
    );
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(api.createProduct).toHaveBeenCalledWith({
      sku: "LAP-1",
      slug: "lap-1",
      name: "Laptop",
      description: "",
      brand: "Acme",
      category_id: 2,
      price_cents: 149999,
      list_price_cents: null,
      specifications: { ram_gb: 16 },
      images: [
        {
          url: "/demo/a.svg",
          alt_text: "Front view",
          attribution: "Demo",
          license: "Unspecified",
        },
      ],
    });
  });

  it("shows a fixed message for a server conflict, never server text", async () => {
    const user = userEvent.setup();
    api.createProduct.mockRejectedValue(problem(409, "sku_taken"));
    form({ product: null });
    await user.type(screen.getByLabelText("SKU"), "X");
    await user.type(screen.getByLabelText("Slug"), "x");
    await user.type(screen.getByLabelText("Name"), "X");
    await user.type(screen.getByLabelText("Brand"), "X");
    await user.selectOptions(screen.getByLabelText("Category"), "4");
    await user.type(screen.getByLabelText("Price"), "5");
    await user.click(
      screen.getByRole("button", { name: "Create draft product" }),
    );
    expect(
      await screen.findByText("That SKU is already used. Choose another."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/server text/)).toBeNull();
  });

  it("is read-only without write access", () => {
    form({ product: product(), readOnly: true });
    expect(screen.getByLabelText("Name")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  });
});

describe("ProductEditor", () => {
  const editor = (over: Partial<Parameters<typeof ProductEditor>[0]> = {}) =>
    render(
      <ProductEditor
        initial={product()}
        categories={sampleTree()}
        brands={[]}
        canWrite
        {...over}
      />,
    );

  it("shows exact stock read-only with an inventory link", () => {
    editor();
    expect(screen.getByText("42")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Manage inventory" }),
    ).toHaveAttribute("href", "/admin/inventory");
  });

  it("saves with the version it was read with, then uses the new version", async () => {
    const user = userEvent.setup();
    api.updateProduct.mockResolvedValue(
      product({
        name: "Renamed",
        updated_at: "2026-12-03T00:00:00Z",
        on_hand: undefined,
      }),
    );
    editor();
    await user.clear(screen.getByLabelText("Name"));
    await user.type(screen.getByLabelText("Name"), "Renamed");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Changes saved.")).toBeInTheDocument();
    expect(api.updateProduct.mock.calls[0]?.[1]).toMatchObject({
      updated_at: "2026-12-02T09:00:00Z",
      name: "Renamed",
      price_cents: 149999,
    });
    expect(screen.getByText("42")).toBeInTheDocument(); // stock kept
    expect(screen.getByLabelText("Name")).toHaveValue("Renamed");
  });

  it("offers a reload on stale_record and loads the latest version", async () => {
    const user = userEvent.setup();
    api.updateProduct.mockRejectedValue(problem(409, "stale_record"));
    api.getProduct.mockResolvedValue(
      product({ name: "Fresh", updated_at: "2026-12-04T00:00:00Z" }),
    );
    editor();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(
      await screen.findByText(/changed since you opened it/),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Reload the latest version" }),
    );
    await waitFor(() =>
      expect(screen.getByLabelText("Name")).toHaveValue("Fresh"),
    );
    expect(api.getProduct).toHaveBeenCalledWith(7);
  });

  it("activates through a confirmation dialog", async () => {
    const user = userEvent.setup();
    api.setStatus.mockResolvedValue(
      product({ status: "active", updated_at: "2026-12-05T00:00:00Z" }),
    );
    editor();
    await user.click(screen.getByRole("button", { name: "Activate" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(api.setStatus).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Activate" }));
    await waitFor(() =>
      expect(api.setStatus).toHaveBeenCalledWith(7, {
        status: "active",
        updated_at: "2026-12-02T09:00:00Z",
      }),
    );
    expect(
      await screen.findByRole("button", { name: "Archive" }),
    ).toBeInTheDocument();
  });

  it("keeps the dialog open and shows activation_blocked clearly", async () => {
    const user = userEvent.setup();
    api.setStatus.mockRejectedValue(problem(409, "activation_blocked"));
    editor();
    await user.click(screen.getByRole("button", { name: "Activate" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "Activate" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      /cannot be activated yet/,
    );
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
  });

  it("offers the right actions per status and hides them without write access", () => {
    const { unmount } = editor({ initial: product({ status: "archived" }) });
    expect(
      screen.getByRole("button", { name: "Restore to draft" }),
    ).toBeInTheDocument();
    unmount();
    editor({ canWrite: false });
    expect(screen.queryByRole("button", { name: "Activate" })).toBeNull();
  });
});
