/** Astryx `Card` colour of each department; `themes/eshop` points them at the app's tint tokens. */
const TINTS = {
  "laptops-computers": "blue",
  "smartphones-tablets": "purple",
  "tvs-monitors": "cyan",
  "gaming-consoles-accessories": "pink",
  "computer-components": "green",
  "storage-networking": "teal",
  audio: "orange",
  "electronics-accessories": "yellow",
} as const;

type Department = keyof typeof TINTS;
export type CategoryTint = (typeof TINTS)[Department] | "muted";

/** A department has a drawing in `public/demo/placeholders` and a tint. */
export function isDepartment(slug: string | undefined): slug is Department {
  return slug !== undefined && Object.hasOwn(TINTS, slug);
}

/** The tint of a top-level category; unknown categories stay neutral. */
export function categoryTint(slug: string | undefined): CategoryTint {
  return isDepartment(slug) ? TINTS[slug] : "muted";
}
