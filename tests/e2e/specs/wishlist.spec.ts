// CW-06: wishlist on the product page and in the account area.
import { getCart } from "../support/commerce";
import { expect, test } from "../support/fixtures";

test("a guest sees a sign-in link instead of the wishlist toggle", async ({ page, catalog }) => {
  await page.goto(`/p/${catalog.product.slug}`);
  const link = page.getByRole("link", { name: "Sign in to save to wishlist" });
  await expect(link).toHaveAttribute("href", /\/sign-in\?next=.*%2Fp%2F/);
  await link.click();
  await expect(page).toHaveURL(/\/sign-in/);
});

test("a guest is sent to sign in from the wishlist page", async ({ page }) => {
  await page.goto("/account/wishlist");
  await expect(page).toHaveURL(/\/sign-in\?next=/);
});

test("a customer saves a product, finds it in the account and moves it to the cart", async ({
  signedInPage: page,
  catalog,
}) => {
  const product = catalog.product;
  await page.goto("/account/wishlist");
  await expect(page.getByRole("heading", { name: "Your wishlist is empty" })).toBeVisible();

  await page.goto(`/p/${product.slug}`);
  const toggle = page.getByRole("button", { name: `Wishlist : ${product.name}` });
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await expect(page.getByRole("button", { name: `Wishlist : ${product.name}` })).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  await page.goto("/account/wishlist");
  const entry = page.getByRole("list", { name: "Wishlist" }).getByRole("listitem");
  await expect(entry).toHaveCount(1);
  await expect(entry.getByRole("link", { name: product.name })).toBeVisible();

  await page.getByRole("button", { name: `Move to cart : ${product.name}` }).click();
  await expect(page.getByRole("heading", { name: "Your wishlist is empty" })).toBeVisible();
  const cart = await getCart(page.context().request);
  expect(cart.lines.map((l) => l.product.product_id)).toEqual([product.product_id]);
  await page.goto("/cart");
  await expect(page.getByLabel(`Quantity of ${product.name}`)).toHaveValue("1");
});

test("a saved product can be removed from the wishlist page", async ({
  signedInPage: page,
  catalog,
}) => {
  const product = catalog.product;
  await page.goto(`/p/${product.slug}`);
  await page.getByRole("button", { name: `Wishlist : ${product.name}` }).click();
  await expect(page.getByRole("status").filter({ hasText: "Saved" })).toHaveText(/Saved/);
  await page.goto("/account/wishlist");
  await page.getByRole("button", { name: `Remove : ${product.name}` }).click();
  await expect(page.getByRole("heading", { name: "Your wishlist is empty" })).toBeVisible();
});
