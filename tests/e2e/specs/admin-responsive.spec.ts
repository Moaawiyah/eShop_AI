// NFR-USE-001 for the back office: no sideways page scroll (tables scroll in their own region),
// a collapsible sidebar on desktop and a keyboard-operable drawer on mobile.
import { expect, test } from "../support/admin-fixtures";
import { ADMIN_PAGES } from "../support/admin-pages";
import { expectNoHorizontalOverflow } from "../support/checks";

for (const def of ADMIN_PAGES) {
  test(`${def.name}: no horizontal page overflow; wide tables scroll inside their region`, async ({
    page,
    sample,
  }) => {
    await page.goto(def.path(sample));
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    await expectNoHorizontalOverflow(page);
    const unscrollable = await page.evaluate(() =>
      Array.from(document.querySelectorAll("main table")).filter((table) => {
        if (table.closest(".sr-only")) return false; // visually hidden text alternative
        let node: HTMLElement | null = table.parentElement;
        while (node && node.tagName !== "MAIN") {
          if (["auto", "scroll"].includes(getComputedStyle(node).overflowX)) return false;
          node = node.parentElement;
        }
        return true;
      }).length,
    );
    expect(unscrollable, "tables outside a scroll container").toBe(0);
  });
}

test("the sidebar collapses and expands on desktop", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "the sidebar is a desktop element");
  await page.goto("/admin");
  const sidebar = page.locator("#admin-sidebar");
  await expect(sidebar).toHaveAttribute("data-collapsed", "false");
  const wide = (await sidebar.boundingBox())?.width ?? 0;
  const toggle = page.getByRole("button", { name: "Collapse sidebar" });
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await toggle.click();
  await expect(sidebar).toHaveAttribute("data-collapsed", "true");
  await expect(async () => {
    expect((await sidebar.boundingBox())?.width ?? wide).toBeLessThan(wide / 2);
  }).toPass();
  // Links keep their accessible names while collapsed.
  await expect(sidebar.getByRole("link", { name: "Products" })).toBeVisible();
  const expand = page.getByRole("button", { name: "Expand sidebar" });
  await expect(expand).toHaveAttribute("aria-expanded", "false");
  await expand.click();
  await expect(sidebar).toHaveAttribute("data-collapsed", "false");
});

test("the drawer opens, traps focus and closes with the keyboard on mobile", async ({ page }, info) => {
  test.skip(info.project.name !== "mobile", "the drawer is a mobile element");
  await page.goto("/admin");
  await expect(page.locator("#admin-sidebar")).toBeHidden();
  const trigger = page.getByRole("button", { name: "Open admin menu" });
  await trigger.focus();
  await page.keyboard.press("Enter");
  const drawer = page.getByRole("dialog", { name: "eShop_AI Admin" });
  await expect(drawer).toBeVisible();
  const nav = drawer.getByRole("navigation", { name: "Admin mobile" });
  await expect(nav.getByRole("link", { name: "Products" })).toBeVisible();
  await page.keyboard.press("Tab");
  expect(await page.evaluate(() => document.activeElement?.closest("[role=dialog]") !== null)).toBe(true);
  await page.keyboard.press("Escape");
  await expect(drawer).toBeHidden();
  await expect(trigger).toBeFocused();

  // Choosing a destination closes the drawer and navigates.
  await page.keyboard.press("Enter");
  await expect(drawer).toBeVisible();
  await nav.getByRole("link", { name: "Orders" }).click();
  await expect(page).toHaveURL(/\/admin\/orders$/);
  await expect(drawer).toBeHidden();
});
