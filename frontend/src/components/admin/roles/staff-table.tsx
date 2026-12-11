import { EmptyTable } from "@/components/admin/load-error";
import type { AdminUser } from "@/lib/api/models";

import { roleLabel } from "@/lib/admin/roles";

import { RevokeRoleDialog } from "./revoke-role-dialog";

/** Staff with their roles. Names and emails are rendered as text only. */
export function StaffTable({ users }: { users: readonly AdminUser[] }) {
  if (users.length === 0) {
    return (
      <EmptyTable
        title="No staff yet"
        hint="Users with a back-office role will appear here."
      />
    );
  }
  return (
    <div className="relative overflow-x-auto rounded-2xl border bg-card">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">Back-office users and their roles</caption>
        <thead className="border-b text-muted-foreground">
          <tr>
            <th scope="col" className="px-4 py-3 font-medium">
              User
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              Status
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              Roles
            </th>
          </tr>
        </thead>
        <tbody className="divide-y">
          {users.map((user) => (
            <tr key={user.id}>
              <th scope="row" className="px-4 py-3 font-normal">
                <p className="font-medium">{user.display_name}</p>
                <p className="text-muted-foreground">{user.email}</p>
              </th>
              <td className="px-4 py-3">
                {user.is_active ? "Active" : "Disabled"}
              </td>
              <td className="px-4 py-3">
                <ul className="flex flex-wrap items-center gap-2">
                  {user.roles.map((role) => (
                    <li key={role} className="flex items-center gap-2">
                      <span className="rounded-full bg-secondary px-2.5 py-0.5 text-xs font-medium text-secondary-foreground">
                        {roleLabel(role)}
                      </span>
                      <RevokeRoleDialog
                        userId={user.id}
                        displayName={user.display_name}
                        role={role}
                      />
                    </li>
                  ))}
                </ul>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
