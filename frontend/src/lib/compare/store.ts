import type { CompareItem } from "./rules";
import { STORAGE_KEY } from "./storage";

/**
 * Session-scoped store backed by sessionStorage, shaped for
 * `useSyncExternalStore`. The snapshot is the raw stored text, so it is
 * referentially stable between changes. When storage is blocked the value
 * lives in memory for the page's lifetime.
 */
let cached: string | null = null;
const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((listener) => listener());
}

export function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getSnapshot(): string {
  if (cached === null) {
    try {
      cached = window.sessionStorage.getItem(STORAGE_KEY) ?? "";
    } catch {
      cached = "";
    }
  }
  return cached;
}

export function getServerSnapshot(): string {
  return "";
}

export function writeItems(items: readonly CompareItem[]): void {
  cached = JSON.stringify(items);
  try {
    window.sessionStorage.setItem(STORAGE_KEY, cached);
  } catch {
    // best effort: the in-memory copy still serves this page
  }
  emit();
}

/** Forgets the cached text so the next read hits storage (used by tests). */
export function resetStore(): void {
  cached = null;
  emit();
}
