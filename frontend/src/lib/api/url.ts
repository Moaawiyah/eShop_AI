type QueryValue =
  | string
  | number
  | boolean
  | null
  | undefined
  | readonly (string | number | boolean)[];

/** Fills `{name}` placeholders with percent-encoded values. */
export function fillPath(
  template: string,
  params: Readonly<Record<string, string>> | undefined,
): string {
  return template.replace(/\{([^}]+)\}/g, (_match, name: string) => {
    const value = params?.[name];
    if (value === undefined) throw new Error(`Missing path parameter: ${name}`);
    // "." and ".." survive percent-encoding and are normalized away by fetch,
    // which would change the endpoint that is called.
    if (value === "" || value === "." || value === "..") {
      throw new Error(`Invalid path parameter: ${name}`);
    }
    return encodeURIComponent(value);
  });
}

/** Serializes a query object; arrays repeat the key, empty values are dropped. */
export function toQueryString(
  query: Readonly<Record<string, QueryValue>> | undefined,
): string {
  if (!query) return "";
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === null || value === undefined) continue;
    const values = Array.isArray(value) ? value : [value];
    for (const item of values) search.append(key, String(item));
  }
  const text = search.toString();
  return text === "" ? "" : `?${text}`;
}
