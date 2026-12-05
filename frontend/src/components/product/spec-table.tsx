import type { Specification } from "@/lib/api/models";

/**
 * Specifications with units (`display` already includes them). The API does
 * not expose attribute groups, so this is a single, clearly labelled table.
 */
export function SpecTable({
  specifications,
}: {
  specifications: readonly Specification[];
}) {
  if (specifications.length === 0) {
    return (
      <p className="text-muted-foreground">
        No specifications are listed for this product.
      </p>
    );
  }
  return (
    <div className="overflow-hidden rounded-2xl border bg-card">
      <table className="w-full border-collapse text-sm">
        <caption className="sr-only">Product specifications</caption>
        <tbody>
          {specifications.map((spec) => (
            <tr key={spec.key} className="border-b last:border-b-0">
              <th
                scope="row"
                className="w-2/5 bg-muted/40 px-4 py-3 text-left font-medium"
              >
                {spec.name}
              </th>
              <td className="px-4 py-3">{spec.display}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
