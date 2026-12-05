import type { Page } from "@playwright/test";

/**
 * Waits until React has hydrated the page. Interacting with server-rendered
 * markup before hydration loses clicks, form submissions and focus (seen as
 * CI-only flakiness on slower runners). React marks hydrated host nodes with
 * `__reactFiber$<id>` keys; `<body>` is rendered by the root layout.
 */
export async function waitForHydration(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle");
  await page.waitForFunction(() =>
    Object.keys(document.body).some((key) => key.startsWith("__reactFiber")),
  );
}

/** Makes full page loads (`goto`, `reload`) resolve only after hydration. */
export function hydrateOnNavigation(page: Page): Page {
  const goto = page.goto.bind(page);
  const reload = page.reload.bind(page);
  page.goto = async (...args: Parameters<Page["goto"]>) => {
    const response = await goto(...args);
    await waitForHydration(page);
    return response;
  };
  page.reload = async (...args: Parameters<Page["reload"]>) => {
    const response = await reload(...args);
    await waitForHydration(page);
    return response;
  };
  return page;
}
