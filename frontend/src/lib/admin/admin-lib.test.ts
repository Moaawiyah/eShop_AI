import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";

import {
  parseAuditQuery,
  serializeAuditQuery,
  toApiQuery,
} from "./audit-query";
import { adminErrorMessage } from "./messages";
import {
  ADMIN_NAV_ITEMS,
  firstVisibleHref,
  isNavActive,
  visibleNavItems,
} from "./nav";
import { auditOwnOnly, hasPermission, isStaff } from "./permissions";
import { ROLES, roleLabel } from "./roles";

function problem(status: number, code: string) {
  return new ApiError({ status, code, title: "t", detail: "d" });
}

describe("visibleNavItems", () => {
  it("shows nothing without permissions", () => {
    expect(visibleNavItems([])).toEqual([]);
  });

  it("maps each item to its permission", () => {
    const labels = (permissions: string[]) =>
      visibleNavItems(permissions).map((item) => item.label);
    expect(labels(["audit.read"])).toEqual(["Audit"]);
    expect(labels(["roles.manage", "dashboard.read"])).toEqual([
      "Dashboard",
      "Analytics",
      "Roles",
    ]);
    expect(labels(["catalog.read"])).toEqual(["Products", "Categories"]);
  });

  it("shows all thirteen items to a full administrator", () => {
    const all = ADMIN_NAV_ITEMS.flatMap((item) => item.permission);
    expect(visibleNavItems(all)).toHaveLength(13);
  });
});

describe("nav visibility per role", () => {
  // Permissions per role, copied by hand from SECURITY.md 7 (not imported).
  const labels = (permissions: string[]) =>
    visibleNavItems(permissions).map((item) => item.label);

  it("Catalog Manager: products, categories, inventory, imports, own audit", () => {
    const held = [
      "catalog.read",
      "catalog.write",
      "inventory.read",
      "inventory.write",
      "imports.read",
      "imports.write",
      "audit.read_own",
    ];
    expect(labels(held)).toEqual([
      "Products",
      "Categories",
      "Inventory",
      "Imports",
      "Price sync",
      "Price history",
      "Audit",
    ]);
    expect(firstVisibleHref(held)).toBe("/admin/products");
    expect(auditOwnOnly(held)).toBe(true);
  });

  it("Order Manager: dashboard, analytics, catalog, inventory, orders, customers, own audit", () => {
    const held = [
      "orders.read",
      "orders.write",
      "customers.read",
      "catalog.read",
      "inventory.read",
      "dashboard.read",
      "audit.read_own",
    ];
    expect(labels(held)).toEqual([
      "Dashboard",
      "Analytics",
      "Products",
      "Categories",
      "Inventory",
      "Orders",
      "Customers",
      "Audit",
    ]);
    expect(labels(held)).not.toContain("Roles");
  });

  it("DevOps Operator sees the read-only import and job pages", () => {
    const held = ["ops.read", "ops.ai", "jobs.read", "imports.read"];
    expect(labels(held)).toEqual([
      "Imports",
      "Price sync",
      "Price history",
      "Jobs",
    ]);
    expect(firstVisibleHref(held)).toBe("/admin/imports");
  });

  it("a DevOps Operator never sees write permissions or admin-only pages", () => {
    const held = ["ops.read", "ops.ai", "jobs.read", "imports.read"];
    expect(hasPermission(held, "imports.write")).toBe(false);
    expect(hasPermission(held, "jobs.write")).toBe(false);
    expect(labels(held)).not.toContain("Roles");
  });

  it("a DevOps Operator without jobs access sees nothing", () => {
    const held = ["ops.read", "ops.ai"];
    expect(labels(held)).toEqual([]);
    expect(firstVisibleHref(held)).toBeNull();
  });

  it("Administrator sees everything and the full audit", () => {
    const held = ADMIN_NAV_ITEMS.flatMap((item) => item.permission);
    expect(labels(held)).toHaveLength(13);
    expect(auditOwnOnly(["audit.read", "audit.read_own"])).toBe(false);
  });
});

describe("role descriptions", () => {
  it("describes all four roles", () => {
    expect(ROLES.map((role) => role.value)).toEqual([
      "administrator",
      "catalog_manager",
      "order_manager",
      "devops_operator",
    ]);
    expect(ROLES.every((role) => role.description.length > 20)).toBe(true);
    expect(roleLabel("order_manager")).toBe("Order Manager");
    expect(roleLabel("unknown_role")).toBe("unknown_role");
  });
});

describe("isNavActive", () => {
  const dashboard = ADMIN_NAV_ITEMS.find((i) => i.label === "Dashboard");
  const audit = ADMIN_NAV_ITEMS.find((i) => i.label === "Audit");
  it("matches the dashboard exactly and others by prefix", () => {
    expect(isNavActive(dashboard!, "/admin")).toBe(true);
    expect(isNavActive(dashboard!, "/admin/audit")).toBe(false);
    expect(isNavActive(audit!, "/admin/audit")).toBe(true);
    expect(isNavActive(audit!, "/admin/audit/9")).toBe(true);
    expect(isNavActive(audit!, "/admin/auditing")).toBe(false);
    expect(isNavActive(audit!, null)).toBe(false);
  });
});

describe("isStaff", () => {
  it("is true only for signed-in users with roles or permissions", () => {
    const user = { email: "a@b.c", display_name: "A" };
    expect(isStaff(null)).toBe(false);
    expect(isStaff({ authenticated: false, user: null })).toBe(false);
    expect(isStaff({ authenticated: true, user })).toBe(false);
    expect(
      isStaff({ authenticated: true, user, roles: ["administrator"] }),
    ).toBe(true);
  });
});

describe("audit query", () => {
  it("round-trips filters through URL parameters", () => {
    const query = {
      actorId: 7,
      action: "role.granted",
      targetType: "user",
      targetId: "12",
      from: "2026-12-01",
      to: "2026-12-05",
      page: 3,
    };
    const search = serializeAuditQuery(query);
    expect(Object.fromEntries(new URLSearchParams(search))).toEqual({
      actor_id: "7",
      action: "role.granted",
      target_type: "user",
      target_id: "12",
      from: "2026-12-01",
      to: "2026-12-05",
      page: "3",
    });
    expect(
      parseAuditQuery(Object.fromEntries(new URLSearchParams(search))),
    ).toEqual(query);
  });

  it("omits empty filters and page 1", () => {
    expect(serializeAuditQuery({ page: 1 })).toBe("");
  });

  it("drops invalid values instead of passing them on", () => {
    expect(
      parseAuditQuery({
        actor_id: "abc",
        from: "2026-02-31",
        to: "tomorrow",
        page: "-4",
        action: "  ",
      }),
    ).toEqual({ page: 1 });
  });

  it("sends an inclusive end day as the next day, exclusive, in UTC", () => {
    const api = toApiQuery({ from: "2026-12-01", to: "2026-12-31", page: 2 });
    expect(api.from).toBe("2026-12-01T00:00:00Z");
    expect(api.to).toBe("2027-01-01T00:00:00Z");
    expect(api.page).toBe(2);
  });
});

describe("adminErrorMessage", () => {
  it("explains the documented problem codes", () => {
    expect(adminErrorMessage(problem(409, "last_administrator"))).toMatch(
      /last active administrator/,
    );
    expect(adminErrorMessage(problem(404, "target_not_found"))).toMatch(
      /No matching user/,
    );
  });

  it("falls back on the status and never leaks the server detail", () => {
    expect(adminErrorMessage(problem(403, "other"))).toMatch(/permission/);
    expect(adminErrorMessage(problem(401, "other"))).toMatch(/Sign in/);
    expect(adminErrorMessage(new Error("db password"))).not.toMatch(/db/);
  });
});
