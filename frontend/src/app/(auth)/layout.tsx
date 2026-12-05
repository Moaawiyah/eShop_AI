import type { ReactNode } from "react";

import { SiteShell } from "@/components/layout/site-shell";
import { StorefrontHeader } from "@/components/layout/storefront-header";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return <SiteShell header={<StorefrontHeader />}>{children}</SiteShell>;
}
