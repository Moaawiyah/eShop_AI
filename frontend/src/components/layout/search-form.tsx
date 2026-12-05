import { SearchIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

/** Header search: a plain GET form to `/search?q=`, so it works without JS. */
export function SearchForm({ className }: { className?: string }) {
  return (
    <form action="/search" method="get" role="search" className={className}>
      <label htmlFor="header-search" className="sr-only">
        Search products
      </label>
      <div className="flex gap-1">
        <Input
          id="header-search"
          name="q"
          type="search"
          required
          maxLength={200}
          autoComplete="off"
          placeholder="Search products"
          className="h-10"
        />
        <Button
          type="submit"
          size="icon-lg"
          className="size-10"
          aria-label="Search"
        >
          <SearchIcon aria-hidden="true" />
        </Button>
      </div>
    </form>
  );
}
