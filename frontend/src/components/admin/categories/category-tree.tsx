import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { AdminCategory } from "@/lib/api/models";

type CategoryTreeProps = {
  items: readonly AdminCategory[];
  selectedId: number | null;
  onSelect: (id: number) => void;
};

/**
 * Nested lists (a list inside the item it belongs to) give screen readers the
 * hierarchy; every node is a button, so Tab and Enter work without extra keys.
 */
export function CategoryTree({
  items,
  selectedId,
  onSelect,
}: CategoryTreeProps) {
  if (items.length === 0) return null;
  return (
    <ul className="space-y-1 [&_ul]:mt-1 [&_ul]:ml-4 [&_ul]:border-l [&_ul]:pl-2">
      {items.map((node) => (
        <li key={node.id}>
          <button
            type="button"
            aria-current={node.id === selectedId ? "true" : undefined}
            onClick={() => onSelect(node.id)}
            className={cn(
              "flex min-h-9 w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-sm outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50",
              node.id === selectedId && "bg-accent font-medium",
              node.archived && "text-muted-foreground",
            )}
          >
            <span className="min-w-0 flex-1 truncate">{node.name}</span>
            {node.archived ? <Badge variant="muted">Archived</Badge> : null}
          </button>
          <CategoryTree
            items={node.children}
            selectedId={selectedId}
            onSelect={onSelect}
          />
        </li>
      ))}
    </ul>
  );
}
