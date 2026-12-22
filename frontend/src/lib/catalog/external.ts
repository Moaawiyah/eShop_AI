/** Returns the URL only when it is a plain `https:` URL without credentials; otherwise null. */
export function httpsUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== "https:" || url.username || url.password) return null;
    return url.href;
  } catch {
    return null;
  }
}

export type LicenceInfo = { label: string; href: string | null };

const CC = "https://creativecommons.org";

/**
 * Name and deed link of a licence identifier. Only the known Creative Commons identifiers get a
 * link; anything else is shown as plain text, never linked.
 */
export function licenceInfo(license: string): LicenceInfo {
  const id = license.trim().toLowerCase();
  if (id === "cc0-1.0") {
    return { label: "CC0 1.0", href: `${CC}/publicdomain/zero/1.0/` };
  }
  const sa = /^cc-by-sa-(\d\.\d)$/.exec(id);
  if (sa) {
    return {
      label: `CC BY-SA ${sa[1]}`,
      href: `${CC}/licenses/by-sa/${sa[1]}/`,
    };
  }
  const by = /^cc-by-(\d\.\d)$/.exec(id);
  if (by) {
    return { label: `CC BY ${by[1]}`, href: `${CC}/licenses/by/${by[1]}/` };
  }
  if (id === "public-domain") return { label: "Public domain", href: null };
  return { label: license, href: null };
}

/** "2026-12-22" as "December 22, 2026"; an unreadable value is returned as written. */
export function formatVerifiedOn(value: string): string {
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleDateString("en-US", {
        year: "numeric",
        month: "long",
        day: "numeric",
        timeZone: "UTC",
      });
}
