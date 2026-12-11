import type { Metadata } from "next";
import { Suspense, type ReactNode } from "react";

import { NotAuthorized } from "@/components/admin/not-authorized";
import { AdminShell } from "@/components/layout/admin-shell";
import { SiteShell } from "@/components/layout/site-shell";
import { loadAdminAccess } from "@/lib/admin/access";

export const metadata: Metadata = {
  title: { default: "Admin", template: "%s · eShop_AI" },
  robots: { index: false, follow: false },
};

/**
 * Anonymous visitors are sent to sign-in; signed-in users without any
 * back-office permission get the 403 page. UX only: the backend authorizes
 * every admin request.
 */
async function AdminGate({ children }: { children: ReactNode }) {
  const { permissions, displayName } = await loadAdminAccess();
  if (permissions.length === 0) {
    return (
      <SiteShell>
        <NotAuthorized />
      </SiteShell>
    );
  }
  return (
    <AdminShell permissions={permissions} displayName={displayName}>
      {children}
    </AdminShell>
  );
}

export default function AdminLayout({ children }: { children: ReactNode }) {
  return (
    <Suspense
      fallback={
        <div role="status" className="p-8 text-muted-foreground">
          Loading admin
        </div>
      }
    >
      <AdminGate>{children}</AdminGate>
    </Suspense>
  );
}
