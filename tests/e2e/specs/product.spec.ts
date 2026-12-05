// CW-04, AC-029: product details, reviews, availability categories only.
import { expectNoCardFields, expectNoExactStock } from "../support/checks";
import { expect, test } from "../support/fixtures";

test("product page shows gallery, specifications and labelled demo reviews", async ({
  page,
  catalog,
}) => {
  await page.goto(`/p/${catalog.product.slug}`);
  await expect(page.getByRole("heading", { level: 1, name: catalog.product.name })).toBeVisible();
  const image = page.locator("main img").first();
  await expect(image).toBeVisible();
  await expect(image).toHaveAttribute("alt", /\S/);
  // The seeded products have one image each, so the thumbnail strip (keyboard
  // operable, covered by unit tests) is not rendered here.

  const specs = page.getByRole("table", { name: "Product specifications" });
  await expect(specs).toBeVisible();
  expect(await specs.getByRole("row").count()).toBeGreaterThan(2);
  await expect(specs.getByRole("rowheader").first()).not.toBeEmpty();

  const reviews = page.getByRole("region", { name: "Customer reviews" });
  await expect(reviews).toContainText("synthetic demo content");
  await expect(reviews.getByText("Demo review — synthetic data").first()).toBeVisible();
});

test("availability is a category and never an exact count (AC-029)", async ({
  page,
  request,
  catalog,
}) => {
  const detail = await request.get(`/api/v1/products/${catalog.product.slug}`);
  const body = await detail.text();
  expect(body).not.toMatch(/"(stock|quantity|on_hand|available_quantity|stock_quantity)"\s*:\s*\d/i);

  for (const url of [`/p/${catalog.product.slug}`, `/c/${catalog.category.slug}`, "/"]) {
    await page.goto(url);
    if (url !== "/") {
      const badge = page.locator("main").getByText(/^(In stock|Low stock|Out of stock)$/);
      await expect(badge.locator("visible=true").first()).toBeVisible();
    }
    await expectNoExactStock(page);
    await expectNoCardFields(page);
  }
});
