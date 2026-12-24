import { useIsRealworld } from "@/components/catalog/profile-context";
import type {
  AssistantComparison,
  AssistantProduct,
} from "@/lib/assistant/models";

type ReplyComparisonProps = {
  comparison: AssistantComparison;
  products: readonly AssistantProduct[];
};

/** Specification table from the structured `comparison` field. */
export function ReplyComparison({
  comparison,
  products,
}: ReplyComparisonProps) {
  const realworld = useIsRealworld();
  if (comparison.rows.length === 0) return null;
  const names = comparison.slugs.map(
    (slug) => products.find((p) => p.slug === slug)?.name ?? slug,
  );
  return (
    <div
      role="region"
      aria-label="Specification comparison"
      // Keyboard users must be able to scroll a wide table.
      tabIndex={0}
      className="overflow-x-auto rounded-xl border bg-card"
    >
      <table className="w-full min-w-max text-left text-sm">
        <caption className="sr-only">
          Specifications of {names.join(", ")}. Rows marked “differs” have
          different values.
        </caption>
        <thead>
          <tr className="border-b bg-muted/50">
            <th scope="col" className="px-3 py-2 font-medium">
              Specification
            </th>
            {names.map((name, index) => (
              <th
                key={comparison.slugs[index]}
                scope="col"
                className="px-3 py-2 font-medium"
              >
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {comparison.rows.map((row) => (
            <tr
              key={row.key}
              className={row.differs ? "bg-primary/5" : undefined}
            >
              <th scope="row" className="px-3 py-2 font-medium">
                {row.name}
                {row.unit ? (
                  <span className="font-normal text-muted-foreground">
                    {" "}
                    ({row.unit})
                  </span>
                ) : null}
                {row.differs ? (
                  <span className="ml-2 rounded-full bg-secondary px-2 py-0.5 text-xs font-normal text-secondary-foreground">
                    differs
                  </span>
                ) : null}
              </th>
              {comparison.slugs.map((slug, index) => (
                <td key={slug} className="px-3 py-2">
                  {row.cells[index] ?? (
                    <span className="text-muted-foreground">
                      <span aria-hidden="true">–</span>
                      <span className="sr-only">
                        {realworld ? "Not stated" : "Not specified"}
                      </span>
                    </span>
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
