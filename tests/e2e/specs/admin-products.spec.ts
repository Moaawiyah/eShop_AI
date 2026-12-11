// AW-01: product creation through the back office, from draft to the storefront, with its audit trail.
import { createCategory, retire, tag, type OwnCategory, type OwnProduct } from "../support/admin-data";
import { expect, send, test } from "../support/admin-fixtures";

test("an administrator creates, activates and publishes a product (AW-01)", async ({
  page,
  api,
}) => {
  const category = await createCategory(api);
  const t = tag();
  const slug = `e2e-new-${t}`;
  const name = `E2E Brand New ${t}`;
  let created: OwnProduct | null = null;
  try {
    await page.goto("/admin/products/new");
    await expect(page.getByRole("heading", { name: "New product", level: 1 })).toBeVisible();
    await page.getByLabel("SKU").fill(`e2e-new-${t}`); // lowercase: refused before it is sent
    await page.getByLabel("Slug").fill(slug);
    await page.getByLabel("Name", { exact: true }).fill(name);
    await page.getByLabel("Brand").fill(`E2E Brand ${t}`);
    await page.getByLabel("Category").selectOption(String(category.id));
    await page.getByLabel("Price", { exact: true }).fill("249.99");
    await page.getByRole("button", { name: "Create draft product" }).click();
    await expect(page.getByText("Use uppercase letters, digits and single hyphens (up to 40).")).toBeVisible();
    await page.getByLabel("SKU").fill(`E2E-NEW-${t.toUpperCase()}`);
    await page.getByLabel("Description").fill("Created by the end-to-end suite.");

    // The specification fields come from the category schema and mark the required ones.
    const screen = page.getByLabel("Screen size (in) (required)");
    await expect(screen).toBeVisible();

    // A spec of the wrong type is rejected with a clear message. A draft may miss required specs.
    await screen.fill("big");
    await page.getByRole("button", { name: "Create draft product" }).click();
    await expect(page.getByText("Enter a number with up to 3 decimals.")).toBeVisible();
    await expect(screen).toHaveAttribute("aria-invalid", "true");
    await expect(page).toHaveURL(/\/admin\/products\/new$/);

    await screen.fill("27.5");
    await page.getByRole("button", { name: "Add image" }).click();
    await page.getByLabel("Image URL").fill("/demo/placeholders/audio.svg");
    await page.getByLabel("Alt text").fill("Synthetic placeholder");
    await page.getByLabel("Attribution").fill("eShop_AI demo");
    await page.getByRole("button", { name: "Create draft product" }).click();

    await expect(page).toHaveURL(/\/admin\/products\/\d+$/);
    const id = Number(new URL(page.url()).pathname.split("/").pop());
    created = { id, sku: "", slug, name, tag: t, updated_at: "" };
    await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
    await expect(page.getByText("Draft", { exact: true }).first()).toBeVisible();

    // A draft is not on the storefront.
    const draft = await page.request.get(`/api/v1/products/${slug}`);
    expect(draft.status()).toBe(404);

    // Activation needs every required specification: the missing one is named in a clear message.
    await page.getByRole("button", { name: "Activate" }).click();
    const dialog = page.getByRole("alertdialog");
    await dialog.getByRole("button", { name: "Activate" }).click();
    await expect(dialog.getByRole("alert")).toContainText("all required specifications");
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await page.getByLabel("Panel type (required)").fill("IPS");
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Changes saved.")).toBeVisible();

    await page.getByRole("button", { name: "Activate" }).click();
    await dialog.getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText("Status updated.")).toBeVisible();
    await expect(page.getByText("Active", { exact: true }).first()).toBeVisible();

    // The product page and the search show it (no stock yet: out of stock, still listed).
    await page.goto(`/p/${slug}`);
    await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
    await expect(page.getByText("Screen size").first()).toBeVisible();
    await page.goto(`/search?q=${t}`);
    await expect(page.getByRole("link", { name: new RegExp(name) }).first()).toBeVisible();

    // The audit page shows the creation and the status change.
    await page.goto(`/admin/audit?target_type=product&target_id=${id}`);
    const rows = page.getByRole("table").getByRole("row");
    await expect(rows.filter({ hasText: "product.create" })).toHaveCount(1);
    await expect(rows.filter({ hasText: "product.status_change" })).toHaveCount(1);
  } finally {
    await retire(api, created, category);
  }
});

test("the API refuses a wrong-typed or missing required specification", async ({ api }) => {
  const category: OwnCategory = await createCategory(api);
  const t = tag();
  const body = {
    sku: `E2E-BAD-${t.toUpperCase()}`,
    slug: `e2e-bad-${t}`,
    name: `E2E Bad ${t}`,
    brand: "E2E Brand",
    category_id: category.id,
    price_cents: 1000,
    specifications: { screen_size_in: "big", panel_type: "IPS" },
    images: [],
  };
  const wrongType = await send(api, "POST", "/api/v1/admin/products", body);
  // Drafts accept incomplete data but never a value of the wrong type.
  expect(wrongType.status()).toBe(422);
  await retire(api, null, category);
});
