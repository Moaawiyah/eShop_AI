import type { Specification } from "@/lib/api/models";
import { httpsUrl } from "@/lib/catalog/external";

import { ExternalLink } from "./attribution";

type Identifiers = { mpn?: string | null; gtin?: string | null };

function distinctSources(specifications: readonly Specification[]): string[] {
  const urls = specifications
    .map((spec) => httpsUrl(spec.source_url))
    .filter((url): url is string => url !== null);
  return [...new Set(urls)];
}

/**
 * Specifications with units (`display` already includes them). The API does
 * not expose attribute groups, so this is a single, clearly labelled table.
 * A verified product adds its MPN and GTIN, and links each value's source: one
 * list below the table when every value has the same source, else a link per row.
 */
export function SpecTable({
  specifications,
  identifiers,
}: {
  specifications: readonly Specification[];
  /** Manufacturer part number and GTIN of a verified real product. */
  identifiers?: Identifiers;
}) {
  const ids = [
    identifiers?.mpn
      ? {
          key: "mpn",
          name: "Manufacturer part number (MPN)",
          value: identifiers.mpn,
        }
      : null,
    identifiers?.gtin
      ? { key: "gtin", name: "GTIN", value: identifiers.gtin }
      : null,
  ].filter((row) => row !== null);
  if (specifications.length === 0 && ids.length === 0) {
    return (
      <p className="text-muted-foreground">
        No specifications are listed for this product.
      </p>
    );
  }
  const sources = distinctSources(specifications);
  const perRow = sources.length > 1;
  return (
    <>
      <div className="overflow-hidden rounded-2xl border bg-card">
        <table className="w-full border-collapse text-sm">
          <caption className="sr-only">Product specifications</caption>
          <tbody>
            {ids.map((row) => (
              <tr key={row.key} className="border-b last:border-b-0">
                <th
                  scope="row"
                  className="w-2/5 bg-muted/40 px-4 py-3 text-left font-medium"
                >
                  {row.name}
                </th>
                <td className="px-4 py-3 font-mono">{row.value}</td>
              </tr>
            ))}
            {specifications.map((spec) => (
              <tr key={spec.key} className="border-b last:border-b-0">
                <th
                  scope="row"
                  className="w-2/5 bg-muted/40 px-4 py-3 text-left font-medium"
                >
                  {spec.name}
                </th>
                <td className="px-4 py-3">
                  {spec.display}
                  {perRow && httpsUrl(spec.source_url) ? (
                    <>
                      {" "}
                      <span className="text-xs">
                        (
                        <ExternalLink
                          href={spec.source_url}
                          label={`Source for ${spec.name}`}
                        >
                          source
                        </ExternalLink>
                        )
                      </span>
                    </>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {sources.length === 1 ? (
        <div className="mt-3 text-xs text-muted-foreground">
          <h3 className="font-semibold text-foreground">
            Specification sources
          </h3>
          <ul className="list-none">
            {sources.map((url) => (
              <li key={url} className="break-all">
                <ExternalLink href={url}>{url}</ExternalLink>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </>
  );
}
