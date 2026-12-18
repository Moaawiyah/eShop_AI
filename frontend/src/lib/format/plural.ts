const rules = new Intl.PluralRules("en-US");

/** English noun agreement: only a count of exactly one takes the singular ("1 reviewer", "0 reviewers"). */
export function pluralize(
  count: number,
  singular: string,
  plural: string = `${singular}s`,
): string {
  return rules.select(count) === "one" ? singular : plural;
}

/** "1 reviewer", "0 reviewers", "3 reviewers". */
export function countOf(
  count: number,
  singular: string,
  plural?: string,
): string {
  return `${count} ${pluralize(count, singular, plural)}`;
}
