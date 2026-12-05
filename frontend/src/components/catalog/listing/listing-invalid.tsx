import { ListingMessage } from "./listing-message";

/** Shown when the API rejects the filters in the URL (422); no internals. */
export function ListingInvalid({
  clearAllHref,
  searchHint,
}: {
  clearAllHref: string;
  searchHint?: boolean;
}) {
  return (
    <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
      <ListingMessage
        tone="error"
        title={
          searchHint
            ? "We could not run that search"
            : "Those filters can't be applied"
        }
        action={{
          href: searchHint ? "/search" : clearAllHref,
          label: searchHint ? "Start a new search" : "Clear all filters",
        }}
      >
        <p>
          {searchHint
            ? "Search needs a word of at least two letters or a number, and filters must be valid for the chosen category."
            : "One or more filters in this link are not valid. Clear them to see all products."}
        </p>
      </ListingMessage>
    </div>
  );
}
