"use client";

import { ChevronDownIcon } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { CategoryNode } from "@/lib/api/models";

/** Desktop category navigation: a menu of the top-level categories. */
export function CategoryMenu({
  categories,
}: {
  categories: readonly CategoryNode[];
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" className="h-9 px-3 text-sm">
          Categories
          <ChevronDownIcon aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="min-w-56">
        {categories.map((category) => (
          <DropdownMenuItem key={category.slug} asChild>
            <Link href={`/c/${encodeURIComponent(category.slug)}`}>
              {category.name}
            </Link>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
