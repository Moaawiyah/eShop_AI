import type { ReactNode } from "react";

import { CompareProvider } from "@/components/compare/compare-provider";
import { CompareTray } from "@/components/compare/compare-tray";
import { SiteShell } from "@/components/layout/site-shell";
import { StorefrontHeader } from "@/components/layout/storefront-header";
import { StorefrontTheme } from "@/components/layout/storefront-theme";

export default function StorefrontLayout({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <CompareProvider>
      <StorefrontTheme>
        <SiteShell header={<StorefrontHeader />}>{children}</SiteShell>
        <CompareTray />
      </StorefrontTheme>
    </CompareProvider>
  );
}
