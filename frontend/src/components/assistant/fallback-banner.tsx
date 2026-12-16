import { SearchIcon } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";

const DEFAULT_NOTICE =
  "The assistant is not available right now, so these results come from a keyword search of the catalog.";
const MAX_QUERY = 120;

/** Keyword-search fallback: the notice from the API plus a link to search. */
export function FallbackBanner({
  notice,
  query,
}: {
  notice?: string | null;
  query: string;
}) {
  const term = query.trim().slice(0, MAX_QUERY);
  return (
    <div
      role="status"
      className="flex flex-col gap-3 rounded-xl border border-warning-text/30 bg-warning-surface p-4 text-warning-text sm:flex-row sm:items-center sm:justify-between"
    >
      <p className="text-sm">{notice ?? DEFAULT_NOTICE}</p>
      {term !== "" ? (
        <Button asChild variant="outline" className="shrink-0 self-start">
          <Link href={`/search?q=${encodeURIComponent(term)}`}>
            <SearchIcon aria-hidden="true" />
            Search the catalog
          </Link>
        </Button>
      ) : null}
    </div>
  );
}
