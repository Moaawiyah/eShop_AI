"use client";

import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import { MAX_COMPARE, canAdd, type CompareItem } from "@/lib/compare/rules";
import {
  getServerSnapshot,
  getSnapshot,
  subscribe,
  writeItems,
} from "@/lib/compare/store";
import { parseStoredItems } from "@/lib/compare/storage";

type CompareContextValue = {
  items: readonly CompareItem[];
  /** Latest add/remove outcome, announced through a live region. */
  message: string | null;
  isSelected: (slug: string) => boolean;
  toggle: (item: CompareItem) => void;
  remove: (slug: string) => void;
  clear: () => void;
  /** Adopts a comparison opened from a shared URL. */
  replaceAll: (items: readonly CompareItem[]) => void;
  dismissMessage: () => void;
};

const CompareContext = createContext<CompareContextValue | null>(null);

export function useCompare(): CompareContextValue {
  const value = useContext(CompareContext);
  if (!value) throw new Error("useCompare needs a CompareProvider.");
  return value;
}

/** Comparison selection for the session (FR-CMP-001, FR-CMP-003). */
export function CompareProvider({ children }: { children: ReactNode }) {
  const raw = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
  const items = useMemo(() => parseStoredItems(raw), [raw]);
  const [message, setMessage] = useState<string | null>(null);

  const toggle = useCallback(
    (item: CompareItem) => {
      if (items.some((existing) => existing.slug === item.slug)) {
        writeItems(items.filter((existing) => existing.slug !== item.slug));
        setMessage(`Removed ${item.name} from the comparison.`);
        return;
      }
      const result = canAdd(items, item);
      if (!result.ok) {
        setMessage(result.message);
        return;
      }
      writeItems([...items, item]);
      setMessage(
        `Added ${item.name} to the comparison (${items.length + 1} of ${MAX_COMPARE}).`,
      );
    },
    [items],
  );

  const replaceAll = useCallback(
    (next: readonly CompareItem[]) => writeItems(next.slice(0, MAX_COMPARE)),
    [],
  );

  const value = useMemo<CompareContextValue>(
    () => ({
      items,
      message,
      isSelected: (slug) => items.some((item) => item.slug === slug),
      toggle,
      remove: (slug) => {
        const target = items.find((item) => item.slug === slug);
        writeItems(items.filter((item) => item.slug !== slug));
        if (target) setMessage(`Removed ${target.name} from the comparison.`);
      },
      clear: () => {
        writeItems([]);
        setMessage("Comparison cleared.");
      },
      replaceAll,
      dismissMessage: () => setMessage(null),
    }),
    [items, message, toggle, replaceAll],
  );

  return (
    <CompareContext.Provider value={value}>{children}</CompareContext.Provider>
  );
}
