const SLUG = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const MAX_SLUG_LENGTH = 120;

/**
 * The backend's slug format. Check every slug that comes from a URL before it
 * is used in an API path (this also rules out "." and ".." segments).
 */
export function isValidSlug(value: string): boolean {
  return value.length <= MAX_SLUG_LENGTH && SLUG.test(value);
}
