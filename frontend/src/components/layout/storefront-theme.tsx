import "@/themes/eshop/built/astryx-subset.css";
import "@/themes/eshop/built/eshop.css";

import type { ReactNode } from "react";

/**
 * Astryx for the storefront pages. Astryx's `Theme` component would add its runtime to every page;
 * a theme built ahead of time needs just this attribute and its stylesheet. Colours come from the
 * app's own tokens, so both colour modes follow the `.dark` class.
 */
export function StorefrontTheme({ children }: { children: ReactNode }) {
  return <div data-astryx-theme="eshop">{children}</div>;
}
