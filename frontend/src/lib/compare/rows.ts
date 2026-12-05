import type { ProductDetail, Specification } from "@/lib/api/models";

export type CompareRow = {
  key: string;
  name: string;
  /** One cell per product; null when the product lacks the attribute. */
  cells: (Specification | null)[];
  /** True when the products do not all show the same value. */
  differs: boolean;
};

/**
 * Aligns specifications by attribute key. Rows are the union of the products'
 * attributes, in the order the API lists them (category order): an attribute
 * keeps the position of its first appearance.
 */
export function buildCompareRows(
  products: readonly ProductDetail[],
): CompareRow[] {
  const order: string[] = [];
  const names = new Map<string, string>();
  for (const product of products) {
    for (const spec of product.specifications) {
      if (!names.has(spec.key)) {
        names.set(spec.key, spec.name);
        order.push(spec.key);
      }
    }
  }
  return order.map((key) => {
    const cells = products.map(
      (product) => product.specifications.find((s) => s.key === key) ?? null,
    );
    const shown = new Set(cells.map((cell) => cell?.display ?? null));
    return { key, name: names.get(key) ?? key, cells, differs: shown.size > 1 };
  });
}
