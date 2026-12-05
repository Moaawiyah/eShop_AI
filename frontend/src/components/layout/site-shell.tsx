import type { ReactNode } from "react";

import { SiteFooter } from "./site-footer";
import { SiteHeader } from "./site-header";
import { SkipLink } from "./skip-link";

/** Storefront page chrome: skip link, header, main landmark and footer. */
export function SiteShell({
  children,
  header = <SiteHeader />,
}: {
  children: ReactNode;
  /** Replaces the default header (the storefront adds its category menu). */
  header?: ReactNode;
}) {
  return (
    <div className="flex min-h-dvh flex-col">
      <SkipLink />
      {header}
      <main id="main-content" tabIndex={-1} className="flex-1 outline-none">
        {children}
      </main>
      <SiteFooter />
    </div>
  );
}
