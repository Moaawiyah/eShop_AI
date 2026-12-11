/** `Dec 9` for an ISO day, in UTC. */
export const shortDay = (iso: string): string =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });

/** A signed percentage (`+12.5%`); `null` means undefined (previous value was 0). */
export function formatChange(pct: number | null): string {
  if (pct === null) return "n/a";
  return `${pct > 0 ? "+" : ""}${pct.toFixed(1)}%`;
}
