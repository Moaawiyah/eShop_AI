// CW-09: profile and address book; a saved address is offered at checkout.
import { addToCart } from "../support/commerce";
import { chooseOutcome, confirmedOrderNumber, fillAddress, placeOrderButton } from "../support/checkout-ui";
import { expect, test } from "../support/fixtures";

test("a customer changes the display name and the header shows it", async ({
  signedInPage: page,
}) => {
  await page.goto("/account");
  await page.getByLabel("Display name").fill("Grace Hopper-Test");
  await page.getByRole("button", { name: "Save name" }).click();
  await expect(page.getByText("Your display name was saved.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Account menu for Grace Hopper-Test" })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Display name")).toHaveValue("Grace Hopper-Test");

  await page.getByLabel("Display name").fill("   ");
  await page.getByRole("button", { name: "Save name" }).click();
  await expect(page.getByText("Enter a display name.").first()).toBeVisible();
});

test("a customer adds, edits, defaults and deletes addresses", async ({ signedInPage: page }) => {
  await page.goto("/account/addresses");
  await expect(page.getByRole("heading", { name: "No saved addresses" })).toBeVisible();

  await page.getByRole("button", { name: "Add address" }).click();
  await fillAddress(page, { full_name: "Home Address", line1: "10 Home Road" });
  await page.getByRole("button", { name: "Save address" }).click();
  await expect(page.getByText("Address added.")).toBeAttached();
  const list = page.getByRole("list", { name: "Saved addresses" });
  await expect(list.getByRole("listitem")).toHaveCount(1);

  await page.getByRole("button", { name: "Add address" }).click();
  await fillAddress(page, { full_name: "Work Address", line1: "20 Work Avenue" });
  await page.getByLabel("Make this my default address").check();
  await page.getByRole("button", { name: "Save address" }).click();
  const work = list.getByRole("listitem").filter({ hasText: "Work Address" });
  const home = list.getByRole("listitem").filter({ hasText: "Home Address" });
  await expect(work).toContainText("Default");
  await expect(home).not.toContainText("Default");

  await home.getByRole("button", { name: /Set as default/ }).click();
  await expect(home).toContainText("Default");
  await expect(work).not.toContainText("Default");

  await home.getByRole("button", { name: /Edit/ }).click();
  await page.getByLabel("City", { exact: true }).fill("Shelbyville");
  await page.getByRole("button", { name: "Save address" }).click();
  await expect(home).toContainText("Shelbyville");

  await work.getByRole("button", { name: /Delete/ }).click();
  await work.getByRole("button", { name: "Yes, delete" }).click();
  await expect(list.getByRole("listitem")).toHaveCount(1);
  await expect(page.getByText("Work Address")).toHaveCount(0);
  await page.reload();
  await expect(list.getByRole("listitem")).toHaveCount(1);
  await expect(home).toContainText("Shelbyville");
});

test("a saved address is offered and used at checkout", async ({
  signedInPage: page,
  baseURL,
  catalog,
}) => {
  const [item] = catalog.buyable;
  if (!item) throw new Error("no buyable product");
  await page.goto("/account/addresses");
  await page.getByRole("button", { name: "Add address" }).click();
  await fillAddress(page, { full_name: "Saved Sally", line1: "5 Saved Street" });
  await page.getByRole("button", { name: "Save address" }).click();
  await expect(page.getByRole("list", { name: "Saved addresses" }).getByRole("listitem")).toHaveCount(1);

  await addToCart({ request: page.context().request, baseURL: baseURL ?? "" }, item.product_id, 1);
  await page.goto("/checkout");
  const saved = page.getByRole("radio", { name: /Saved Sally/ });
  await expect(saved).toBeChecked();
  await expect(page.getByRole("radio", { name: "Use a new address" })).toBeVisible();
  await expect(page.getByLabel("Address line 1")).toHaveCount(0);
  await chooseOutcome(page, "approved");
  await placeOrderButton(page).click();
  await confirmedOrderNumber(page);
  await expect(page.getByRole("region", { name: "Shipping address" })).toContainText("5 Saved Street");
});
