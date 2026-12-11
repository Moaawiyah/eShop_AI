import Link from "next/link";

import { LoadError } from "@/components/admin/load-error";
import { Pagination } from "@/components/catalog/listing/pagination";
import { Button } from "@/components/ui/button";
import { categoryOptions } from "@/lib/admin/catalog-tree";
import type { Loaded } from "@/lib/admin/load";
import { productListHref, type ProductQuery } from "@/lib/admin/product-query";
import type {
  AdminBrand,
  AdminCategoryTree,
  AdminProductList,
} from "@/lib/api/models";

import { ProductFilters } from "./product-filters";
import { ProductsTable } from "./products-table";

type ProductsViewProps = {
  query: ProductQuery;
  products: Loaded<AdminProductList>;
  categories: Loaded<AdminCategoryTree>;
  brands: Loaded<AdminBrand[]>;
  canWrite: boolean;
};

/** Pure view of the product list: filters, table, pagination, errors. */
export function ProductsView({
  query,
  products,
  categories,
  brands,
  canWrite,
}: ProductsViewProps) {
  const filtered = Boolean(
    query.q || query.status || query.categoryId || query.brand,
  );
  return (
    <div className="space-y-4">
      {canWrite ? (
        <Button asChild size="lg">
          <Link href="/admin/products/new">New product</Link>
        </Button>
      ) : null}
      <ProductFilters
        query={query}
        categories={categories.ok ? categoryOptions(categories.data.items) : []}
        brands={
          brands.ok
            ? brands.data.map((b) => ({ value: b.slug, label: b.name }))
            : []
        }
      />
      {products.ok ? (
        <>
          <ProductsTable products={products.data.items} filtered={filtered} />
          <Pagination
            page={products.data.pagination.page}
            totalPages={products.data.pagination.total_pages}
            hrefFor={(page) => productListHref({ ...query, page })}
          />
        </>
      ) : (
        <LoadError
          message={products.message}
          correlationId={products.correlationId}
        />
      )}
    </div>
  );
}
