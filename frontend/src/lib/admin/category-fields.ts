const SLUG = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

/** Client-side checks for a category's name and slug (the server re-validates). */
export function validateCategoryFields(values: {
  name: string;
  slug: string;
}): Record<string, string> {
  const errors: Record<string, string> = {};
  const name = values.name.trim();
  if (name === "") errors.name = "Required.";
  else if (name.length > 80) errors.name = "Max 80 characters.";
  const slug = values.slug.trim();
  if (!SLUG.test(slug) || slug.length > 80) {
    errors.slug = "Use lowercase letters, digits and single hyphens.";
  }
  return errors;
}
