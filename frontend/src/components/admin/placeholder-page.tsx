import type { Metadata } from "next";
import { Suspense } from "react";

import type { Permission } from "@/lib/admin/permissions";

import { AdminPage } from "./admin-page";
import { ComingSoon, PageHeader } from "./page-header";

export function placeholderMetadata(title: string): Metadata {
  return { title: `${title} · Admin` };
}

/** Minimal page for a section that a later task fills in. */
export function PlaceholderPage({
  title,
  permission,
}: {
  title: string;
  permission: Permission;
}) {
  return (
    <Suspense fallback={null}>
      <AdminPage permission={permission}>
        <PageHeader title={title} />
        <ComingSoon title={title} />
      </AdminPage>
    </Suspense>
  );
}
