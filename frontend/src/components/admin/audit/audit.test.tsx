import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AuditEvent, AuditList } from "@/lib/api/models";

import { AuditView } from "./audit-view";

const router = { push: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

beforeEach(() => vi.clearAllMocks());

const event: AuditEvent = {
  id: 5,
  occurred_at: "2026-12-05T10:30:00Z",
  actor: { id: 1, email: "root@example.test", display_name: "Root" },
  actor_label: "user:1",
  action: "role.granted",
  target_type: "user",
  target_id: "2",
  changes: {
    roles: { before: [], after: ["administrator"] },
    note: { before: "<img src=x onerror=alert(1)>", after: "ok" },
  },
  correlation_id: "corr-1",
};

function list(items: AuditEvent[], pages = 1): AuditList {
  return {
    items,
    pagination: {
      page: 1,
      page_size: 25,
      total_items: items.length,
      total_pages: pages,
    },
  };
}

describe("AuditView table", () => {
  it("shows time, actor, action and target", () => {
    render(
      <AuditView
        query={{ page: 1 }}
        result={{ ok: true, data: list([event]) }}
      />,
    );
    const row = screen.getByRole("row", { name: /role\.granted/ });
    expect(within(row).getByText(/Dec 5, 2026/)).toBeInTheDocument();
    expect(
      within(row).getByText(/Root \(root@example\.test\)/),
    ).toBeInTheDocument();
    expect(within(row).getByText("role.granted")).toBeInTheDocument();
    expect(within(row).getByText("2")).toBeInTheDocument();
  });

  it("renders changes as plain text, never as HTML", () => {
    const { container } = render(
      <AuditView
        query={{ page: 1 }}
        result={{ ok: true, data: list([event]) }}
      />,
    );
    expect(
      screen.getByText("<img src=x onerror=alert(1)>"),
    ).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText('["administrator"]')).toBeInTheDocument();
  });

  it("falls back on the actor label for system actors", () => {
    render(
      <AuditView
        query={{ page: 1 }}
        result={{
          ok: true,
          data: list([
            { ...event, actor: null, actor_label: "system:cli", changes: {} },
          ]),
        }}
      />,
    );
    expect(screen.getByText("system:cli")).toBeInTheDocument();
    expect(screen.getByText("No recorded changes.")).toBeInTheDocument();
  });

  it("shows a security event's details without a before or after", () => {
    const refused: AuditEvent = {
      ...event,
      actor: null,
      actor_label: "system:security",
      action: "auth.sign_in_locked",
      target_id: "unknown",
      changes: { step: { after: "mfa" } },
    };
    render(
      <AuditView
        query={{ page: 1 }}
        result={{ ok: true, data: list([refused]) }}
      />,
    );
    const row = screen.getByRole("row", { name: /auth\.sign_in_locked/ });
    expect(within(row).getByText("system:security")).toBeInTheDocument();
    expect(within(row).getByText("unknown")).toBeInTheDocument();
    expect(within(row).getByText("mfa").parentElement).toHaveTextContent(
      "Value: mfa",
    );
    expect(row).not.toHaveTextContent(/Before:|After:|\(not set\)/);
  });

  it("shows empty and error states", () => {
    const { rerender } = render(
      <AuditView query={{ page: 1 }} result={{ ok: true, data: list([]) }} />,
    );
    expect(screen.getByText("No audit events found")).toBeInTheDocument();
    rerender(
      <AuditView
        query={{ page: 1 }}
        result={{
          ok: false,
          message: "Request failed",
          correlationId: "req-7",
        }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("req-7");
  });

  it("keeps the filters in the pagination links", () => {
    render(
      <AuditView
        query={{ page: 1, action: "role.granted" }}
        result={{ ok: true, data: list([event], 4) }}
      />,
    );
    expect(screen.getByRole("link", { name: "Next" })).toHaveAttribute(
      "href",
      "/admin/audit?action=role.granted&page=2",
    );
  });
});

describe("own-only audit holders", () => {
  it("sees a notice and no actor filter", () => {
    render(
      <AuditView
        ownOnly
        query={{ page: 1 }}
        result={{ ok: true, data: list([]) }}
      />,
    );
    expect(screen.getByRole("note")).toHaveTextContent(
      "only the audit entries of your own actions",
    );
    expect(screen.queryByLabelText("Actor ID")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Action")).toBeInTheDocument();
  });

  it("full readers keep the actor filter and see no notice", () => {
    render(
      <AuditView query={{ page: 1 }} result={{ ok: true, data: list([]) }} />,
    );
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Actor ID")).toBeInTheDocument();
  });
});

describe("AuditFilters", () => {
  it("pre-fills the fields from the URL state", () => {
    render(
      <AuditView
        query={{ page: 2, actorId: 7, from: "2026-12-01", targetType: "user" }}
        result={{ ok: true, data: list([]) }}
      />,
    );
    expect(screen.getByLabelText("Actor ID")).toHaveValue("7");
    expect(screen.getByLabelText("From (UTC date)")).toHaveValue("2026-12-01");
    expect(screen.getByLabelText("Target type")).toHaveValue("user");
  });

  it("writes the filters to the URL and resets the page", async () => {
    const user = userEvent.setup();
    render(
      <AuditView query={{ page: 3 }} result={{ ok: true, data: list([]) }} />,
    );
    await user.type(screen.getByLabelText("Action"), "role.revoked");
    await user.type(screen.getByLabelText("Actor ID"), "9");
    await user.type(screen.getByLabelText("To (UTC date)"), "2026-12-10");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));

    expect(router.push).toHaveBeenCalledWith(
      "/admin/audit?actor_id=9&action=role.revoked&to=2026-12-10",
    );
  });

  it("drops invalid input instead of putting it in the URL", async () => {
    const user = userEvent.setup();
    render(
      <AuditView query={{ page: 1 }} result={{ ok: true, data: list([]) }} />,
    );
    await user.type(screen.getByLabelText("Actor ID"), "abc");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(router.push).toHaveBeenCalledWith("/admin/audit");
  });
});
