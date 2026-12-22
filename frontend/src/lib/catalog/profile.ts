import type { ListingState } from "./listing-state";

/** `synthetic` (default, fictional demo data) or `realworld` (verified products, simulated commerce). */
export type CatalogProfile = "synthetic" | "realworld";

export const DEFAULT_PROFILE: CatalogProfile = "synthetic";

export function isCatalogProfile(value: unknown): value is CatalogProfile {
  return value === "synthetic" || value === "realworld";
}

/**
 * The `realworld` profile has no ratings: the API answers 422 to `rating_min` and `sort=rating`,
 * so a URL that carries them is cleaned before the API is called. Other profiles are unchanged.
 */
export function forProfile(
  state: ListingState,
  profile: CatalogProfile,
): ListingState {
  if (profile !== "realworld") return state;
  return {
    ...state,
    ratingMin: null,
    sort: state.sort === "rating" ? null : state.sort,
  };
}
