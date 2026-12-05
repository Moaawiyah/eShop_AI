import type { Metadata } from "next";

import { AdoptComparison } from "@/components/compare/adopt-comparison";
import { CompareMessage } from "@/components/compare/compare-message";
import { CompareTable } from "@/components/compare/compare-table";
import { load } from "@/lib/catalog/load";
import { fetchProduct } from "@/lib/catalog/server";
import { toCompareItem } from "@/lib/compare/rules";
import { checkSameTopLevel, parseCompareParam } from "@/lib/compare/url";

export const metadata: Metadata = { title: "Compare products" };

type PageProps = {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <h1 className="mb-8 text-title font-semibold">Compare products</h1>
      {children}
    </div>
  );
}

export default async function ComparePage({ searchParams }: PageProps) {
  const parsed = parseCompareParam((await searchParams).products);
  if (!parsed.ok) {
    return (
      <Shell>
        <CompareMessage title="This comparison link is not valid">
          <p>{parsed.message}</p>
        </CompareMessage>
      </Shell>
    );
  }
  if (parsed.slugs.length === 0) {
    return (
      <Shell>
        <CompareMessage title="Nothing to compare yet" offerSession>
          <p>
            Use “Add to compare” on up to four products from the same category,
            then open the comparison.
          </p>
        </CompareMessage>
      </Shell>
    );
  }
  const loaded = await Promise.all(
    parsed.slugs.map((slug) => load(() => fetchProduct(slug))),
  );
  const products = loaded.flatMap((result) =>
    result.kind === "ok" ? [result.data] : [],
  );
  if (products.length !== loaded.length) {
    return (
      <Shell>
        <CompareMessage title="Some products could not be found">
          <p>
            One or more products in this link no longer exist. Choose products
            again to build a new comparison.
          </p>
        </CompareMessage>
      </Shell>
    );
  }
  const same = checkSameTopLevel(products);
  if (!same.ok) {
    return (
      <Shell>
        <CompareMessage title="These products cannot be compared">
          <p>{same.message}</p>
        </CompareMessage>
      </Shell>
    );
  }
  return (
    <Shell>
      <AdoptComparison items={products.map(toCompareItem)} />
      {products.length < 2 ? (
        <p role="status" className="mb-4 text-muted-foreground">
          Add at least one more product from the same category to compare.
        </p>
      ) : null}
      <CompareTable products={products} />
    </Shell>
  );
}
