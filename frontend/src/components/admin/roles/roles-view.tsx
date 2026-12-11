import { LoadError } from "@/components/admin/load-error";
import { Pagination } from "@/components/catalog/listing/pagination";
import type { AdminUserList } from "@/lib/api/models";
import type { Loaded } from "@/lib/admin/load";

import { GrantRoleForm } from "./grant-role-form";
import { StaffTable } from "./staff-table";

/** Pure view of the roles page: grant form, staff list or its error. */
export function RolesView({ staff }: { staff: Loaded<AdminUserList> }) {
  return (
    <div className="space-y-8">
      <GrantRoleForm />
      <section aria-labelledby="staff-heading">
        <h2 id="staff-heading" className="mb-3 text-lg font-semibold">
          Staff
        </h2>
        {staff.ok ? (
          <>
            <StaffTable users={staff.data.items} />
            <Pagination
              page={staff.data.pagination.page}
              totalPages={staff.data.pagination.total_pages}
              hrefFor={(page) => `/admin/roles?page=${page}`}
            />
          </>
        ) : (
          <LoadError
            message={staff.message}
            correlationId={staff.correlationId}
          />
        )}
      </section>
    </div>
  );
}
