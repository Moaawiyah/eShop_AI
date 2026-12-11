import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminLoading } from "@/components/admin/admin-loading";
import { AdminPage } from "@/components/admin/admin-page";
import { CategoriesView } from "@/components/admin/categories/categories-view";
import { PageHeader } from "@/components/admin/page-header";
import { loadAdminAccess } from "@/lib/admin/access";
import { loadResult } from "@/lib/admin/load";
import { hasPermission } from "@/lib/admin/permissions";
import { fetchCategories } from "@/lib/admin/server";

export const metadata: Metadata = { title: "Categories · Admin" };

async function CategoriesData() {
  const [access, tree] = await Promise.all([
    loadAdminAccess(),
    loadResult(fetchCategories),
  ]);
  return (
    <CategoriesView
      tree={tree}
      canWrite={hasPermission(access.permissions, "catalog.write")}
    />
  );
}

export default function AdminCategoriesPage() {
  return (
    <Suspense fallback={<AdminLoading />}>
      <AdminPage permission="catalog.read">
        <PageHeader title="Categories">
          Organize the catalog and define each category&apos;s specifications.
        </PageHeader>
        <CategoriesData />
      </AdminPage>
    </Suspense>
  );
}
