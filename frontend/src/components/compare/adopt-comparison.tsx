"use client";

import { useEffect } from "react";

import type { CompareItem } from "@/lib/compare/rules";

import { useCompare } from "./compare-provider";

/** Makes a comparison opened from a shared URL the session's selection. */
export function AdoptComparison({ items }: { items: readonly CompareItem[] }) {
  const { replaceAll } = useCompare();
  const key = items.map((item) => item.slug).join(",");
  useEffect(() => {
    replaceAll(items);
    // `key` captures the content of `items`; the array identity changes per render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, replaceAll]);
  return null;
}
