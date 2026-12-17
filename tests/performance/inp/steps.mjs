// Scripted interactions per page: real touch taps, key presses and typing (never `dispatchEvent`).
// A step whose control is missing throws and is counted as skipped; measure.mjs requires enough
// registered interactions, so a broken selector can never produce a silently empty INP.
const typeInSearch = (page) => async () => {
  await page.getByPlaceholder('Search products').first().tap({ timeout: 3000 });
  await page.keyboard.type('laptop', { delay: 120 });
  for (let i = 0; i < 6; i += 1) await page.keyboard.press('Backspace');
};
const tapByName = (page, role, name) => () => page.getByRole(role, { name, exact: false }).first().tap({ timeout: 3000 });

export const steps = {
  home: (page) => [
    ['open menu', tapByName(page, 'button', 'Open menu')],
    ['close menu', () => page.keyboard.press('Escape')],
    ['theme toggle', tapByName(page, 'button', 'Change theme')],
    ['close theme menu', () => page.keyboard.press('Escape')],
    ['search typing', typeInSearch(page)],
    ['tap heading', () => page.locator('h1').first().tap({ timeout: 3000 })],
    ['open menu again', tapByName(page, 'button', 'Open menu')],
    ['close menu again', () => page.keyboard.press('Escape')],
  ],
  listing: (page) => [
    ['open filters', tapByName(page, 'button', 'Filters')],
    ['toggle first facet', () => page.locator('label:has(input[type="checkbox"])').first().tap({ timeout: 3000 })],
    ['toggle second facet', () => page.locator('label:has(input[type="checkbox"])').nth(1).tap({ timeout: 3000 })],
    ['close filters', () => page.keyboard.press('Escape')],
    ['sort with keyboard', async () => { await page.getByLabel('Sort by').first().focus(); await page.keyboard.press('ArrowDown'); }],
    ['sort again', async () => { await page.getByLabel('Sort by').first().focus(); await page.keyboard.press('ArrowDown'); }],
    ['search typing', typeInSearch(page)],
    ['tap result heading', () => page.locator('h1').first().tap({ timeout: 3000 })],
    ['theme toggle', tapByName(page, 'button', 'Change theme')],
    ['close theme menu', () => page.keyboard.press('Escape')],
  ],
  product: (page) => [
    ['add to cart', tapByName(page, 'button', 'Add to cart')],
    ['add to cart again', tapByName(page, 'button', 'Add to cart')],
    ['quantity with keyboard', async () => { await page.getByLabel('Quantity').first().focus(); await page.keyboard.press('ArrowDown'); }],
    ['add to cart third time', tapByName(page, 'button', 'Add to cart')],
    ['compare toggle', tapByName(page, 'button', 'compare')],
    ['wishlist toggle', tapByName(page, 'button', 'wishlist')],
    ['gallery thumbnail', () => page.locator('button:has(img)').nth(1).tap({ timeout: 3000 })],
    ['search typing', typeInSearch(page)],
    ['theme toggle', tapByName(page, 'button', 'Change theme')],
    ['close theme menu', () => page.keyboard.press('Escape')],
  ],
};
