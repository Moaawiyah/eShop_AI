import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { sampleTree } from "@/lib/admin/catalog-test-support";
import { ApiError } from "@/lib/api/errors";

import { CategoriesView } from "./categories-view";

const router = { push: vi.fn(), refresh: vi.fn() };
const api = vi.hoisted(() => ({
  createCategory: vi.fn(),
  updateCategory: vi.fn(),
  moveCategory: vi.fn(),
  archiveCategory: vi.fn(),
  restoreCategory: vi.fn(),
  setAttributes: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/admin/api", () => ({ catalogApi: api }));

beforeEach(() => vi.clearAllMocks());

const problem = (code: string) =>
  new ApiError({ status: 409, code, title: "T", detail: "<b>raw</b>" });

function view(canWrite = true) {
  render(
    <CategoriesView
      tree={{ ok: true, data: { items: sampleTree() } }}
      canWrite={canWrite}
    />,
  );
  return userEvent.setup();
}

async function select(user: ReturnType<typeof view>, name: string | RegExp) {
  await user.click(
    within(screen.getByRole("navigation", { name: "Categories" })).getByRole(
      "button",
      { name },
    ),
  );
}

describe("CategoriesView", () => {
  it("renders the tree as nested lists with the selection marked", async () => {
    const user = view();
    const nav = screen.getByRole("navigation", { name: "Categories" });
    const nested = within(nav).getAllByRole("list");
    expect(nested.length).toBe(3); // root, Electronics children, Laptops children
    expect(within(nav).getByRole("button", { name: /Old/ })).toHaveTextContent(
      "Archived",
    );
    await select(user, "Laptops");
    expect(
      within(nav).getByRole("button", { name: "Laptops" }),
    ).toHaveAttribute("aria-current", "true");
    expect(
      screen.getByRole("heading", { name: "Laptops" }),
    ).toBeInTheDocument();
  });

  it("shows empty and error states", () => {
    const { unmount } = render(
      <CategoriesView tree={{ ok: true, data: { items: [] } }} canWrite />,
    );
    expect(screen.getByText("No categories yet")).toBeInTheDocument();
    unmount();
    render(
      <CategoriesView
        tree={{ ok: false, message: "Down.", correlationId: null }}
        canWrite
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Down.");
  });

  it("excludes the category itself and its descendants from the move targets", async () => {
    const user = view();
    await select(user, "Laptops");
    const options = within(screen.getByLabelText("Move to parent"))
      .getAllByRole("option")
      .map((o) => o.textContent);
    expect(options).toEqual(["Top level", "Electronics", "— Audio"]);
  });

  it("moves to another parent, appending last", async () => {
    const user = view();
    api.moveCategory.mockResolvedValue({});
    await select(user, "Gaming");
    await user.selectOptions(screen.getByLabelText("Move to parent"), "4");
    await user.click(screen.getByRole("button", { name: "Move" }));
    expect(api.moveCategory).toHaveBeenCalledWith(3, {
      updated_at: "2026-12-01T10:00:00Z",
      parent_id: 4,
      position: 1000,
    });
    expect(router.refresh).toHaveBeenCalled();
  });

  it("reorders with up and down; first cannot go up, last cannot go down", async () => {
    const user = view();
    api.moveCategory.mockResolvedValue({});
    await select(user, "Laptops");
    expect(screen.getByRole("button", { name: "Move up" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Move down" }));
    expect(api.moveCategory).toHaveBeenCalledWith(2, {
      updated_at: "2026-12-01T10:00:00Z",
      parent_id: 1,
      position: 1,
    });
    await select(user, "Audio");
    expect(screen.getByRole("button", { name: "Move down" })).toBeDisabled();
  });

  it("shows category_cycle style conflicts with a fixed message", async () => {
    const user = view();
    api.moveCategory.mockRejectedValue(problem("category_depth_exceeded"));
    await select(user, "Audio");
    await user.click(screen.getByRole("button", { name: "Move up" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The category tree would become too deep.",
    );
    expect(screen.queryByText("raw")).toBeNull();
  });

  it("offers a reload on stale_record", async () => {
    const user = view();
    api.updateCategory.mockRejectedValue(problem("stale_record"));
    await select(user, "Audio");
    await user.click(
      screen.getByRole("button", { name: "Save name and slug" }),
    );
    expect(
      await screen.findByText(/changed since you opened it/),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Reload the latest version" }),
    );
    expect(router.refresh).toHaveBeenCalled();
  });

  it("archives and restores", async () => {
    const user = view();
    api.archiveCategory.mockResolvedValue({});
    api.restoreCategory.mockResolvedValue({});
    await select(user, "Audio");
    await user.click(screen.getByRole("button", { name: "Archive category" }));
    expect(api.archiveCategory).toHaveBeenCalledWith(4, {
      updated_at: "2026-12-01T10:00:00Z",
    });
    await select(user, /^Old/);
    await user.click(screen.getByRole("button", { name: "Restore category" }));
    expect(api.restoreCategory).toHaveBeenCalledWith(5, {
      updated_at: "2026-12-01T10:00:00Z",
    });
  });

  it("creates a child category and validates the slug", async () => {
    const user = view();
    api.createCategory.mockResolvedValue({});
    const form = within(screen.getByRole("form", { name: "New category" }));
    await user.type(form.getByLabelText("Name"), "Tablets");
    await user.type(form.getByLabelText("Slug"), "Bad Slug");
    await user.click(form.getByRole("button", { name: "Create category" }));
    expect(api.createCategory).not.toHaveBeenCalled();
    await user.clear(form.getByLabelText("Slug"));
    await user.type(form.getByLabelText("Slug"), "tablets");
    await user.selectOptions(form.getByLabelText("Parent"), "1");
    await user.click(form.getByRole("button", { name: "Create category" }));
    expect(api.createCategory).toHaveBeenCalledWith({
      name: "Tablets",
      slug: "tablets",
      parent_id: 1,
    });
  });

  it("hides every write control without catalog.write", async () => {
    const user = view(false);
    await select(user, "Laptops");
    expect(screen.queryByRole("form", { name: "New category" })).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Archive category" }),
    ).toBeNull();
    expect(screen.getByText(/RAM_GB/)).toBeInTheDocument();
  });
});

describe("attribute schema editor", () => {
  it("adds, reorders and removes, then sends the full replacement with updated_at", async () => {
    const user = view();
    api.setAttributes.mockResolvedValue({});
    await select(user, "Laptops"); // own: ram_gb, touch
    await user.click(screen.getByRole("button", { name: "Add attribute" }));
    const third = screen.getByRole("group", { name: "Attribute 3" });
    await user.type(within(third).getByLabelText("Key"), "weight_kg");
    await user.type(within(third).getByLabelText("Name"), "Weight");
    await user.selectOptions(within(third).getByLabelText("Type"), "numeric");
    await user.type(within(third).getByLabelText("Unit (optional)"), "kg");
    await user.click(within(third).getByLabelText("Filterable"));
    await user.click(within(third).getByRole("button", { name: /Up/ }));
    await user.click(
      within(screen.getByRole("group", { name: "Attribute 1" })).getByRole(
        "button",
        { name: /Remove/ },
      ),
    );
    await user.click(
      screen.getByRole("button", { name: "Save attribute schema" }),
    );
    expect(api.setAttributes).toHaveBeenCalledTimes(1);
    const [id, body] = api.setAttributes.mock.calls[0] as [
      number,
      { updated_at: string; attributes: { key: string }[] },
    ];
    expect(id).toBe(2);
    expect(body.updated_at).toBe("2026-12-01T10:00:00Z");
    expect(body.attributes.map((a) => a.key)).toEqual(["weight_kg", "touch"]);
    expect(body.attributes[0]).toEqual({
      key: "weight_kg",
      name: "Weight",
      data_type: "numeric",
      unit: "kg",
      filterable: true,
      comparable: false,
      required: false,
    });
  });

  it("blocks invalid keys client-side", async () => {
    const user = view();
    await select(user, "Audio");
    await user.click(screen.getByRole("button", { name: "Add attribute" }));
    await user.click(
      screen.getByRole("button", { name: "Save attribute schema" }),
    );
    expect(api.setAttributes).not.toHaveBeenCalled();
    expect(screen.getByText(/Start with a letter/)).toBeInTheDocument();
  });

  it.each([
    ["attribute_in_use", /used by products/],
    ["schema_conflict", /clashes with one on a parent/],
  ])("shows %s clearly", async (code, text) => {
    const user = view();
    api.setAttributes.mockRejectedValue(problem(code));
    await select(user, "Laptops");
    await user.click(
      screen.getByRole("button", { name: "Save attribute schema" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
  });
});
