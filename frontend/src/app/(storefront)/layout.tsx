import type { ReactNode } from "react";

import { CompareProvider } from "@/components/compare/compare-provider";
import { CompareTray } from "@/components/compare/compare-tray";
import { SiteShell } from "@/components/layout/site-shell";
import { StorefrontHeader } from "@/components/layout/storefront-header";

export default function StorefrontLayout({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <CompareProvider>
      <SiteShell header={<StorefrontHeader />}>{children}</SiteShell>
      <CompareTray />
    </CompareProvider>
  );
}
