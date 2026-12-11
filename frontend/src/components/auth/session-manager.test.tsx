import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { SessionInfo } from "@/lib/api/models";

import { SessionManager } from "./session-manager";

const router = { refresh: vi.fn(), replace: vi.fn() };
const api = vi.hoisted(() => ({
  listSessions: vi.fn(),
  revokeSession: vi.fn(),
  revokeOtherSessions: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/auth/auth-api", () => ({ authApi: api }));

const entry = (over: Partial<SessionInfo> = {}): SessionInfo => ({
  id: "public-1",
  created_at: "2026-12-05T12:00:00Z",
  last_seen_at: "2026-12-05T12:30:00Z",
  device: "Chrome on macOS",
  current: true,
  ...over,
});
const other = entry({
  id: "public-2",
  device: "Firefox on Windows",
  current: false,
});

beforeEach(() => {
  vi.clearAllMocks();
});

describe("SessionManager", () => {
  it("lists sessions and marks the current one without a revoke button", async () => {
    api.listSessions.mockResolvedValue({ sessions: [entry(), other] });
    render(<SessionManager signInPath="/sign-in" />);
    expect(await screen.findByText("Chrome on macOS")).toBeVisible();
    expect(screen.getByText("This device")).toBeVisible();
    expect(screen.getAllByRole("button", { name: /^Revoke/ })).toHaveLength(1);
    expect(screen.getAllByText(/Dec 5, 2026/)).toHaveLength(2);
  });

  it("revokes one session after confirmation and reloads", async () => {
    const user = userEvent.setup();
    api.listSessions
      .mockResolvedValueOnce({ sessions: [entry(), other] })
      .mockResolvedValueOnce({ sessions: [entry()] });
    api.revokeSession.mockResolvedValue(undefined);
    render(<SessionManager signInPath="/sign-in" />);
    await user.click(await screen.findByRole("button", { name: /^Revoke/ }));
    expect(api.revokeSession).not.toHaveBeenCalled(); // asks first
    await user.click(screen.getByRole("button", { name: "Yes, sign it out" }));
    await waitFor(() =>
      expect(api.revokeSession).toHaveBeenCalledWith("public-2"),
    );
    expect(
      await screen.findByText("No other sessions are signed in."),
    ).toBeVisible();
  });

  it("keeps the session when the confirmation is declined", async () => {
    const user = userEvent.setup();
    api.listSessions.mockResolvedValue({ sessions: [entry(), other] });
    render(<SessionManager signInPath="/sign-in" />);
    await user.click(await screen.findByRole("button", { name: /^Revoke/ }));
    await user.click(screen.getByRole("button", { name: "Keep it" }));
    expect(api.revokeSession).not.toHaveBeenCalled();
  });

  it("signs out all other sessions", async () => {
    const user = userEvent.setup();
    api.listSessions
      .mockResolvedValueOnce({ sessions: [entry(), other] })
      .mockResolvedValueOnce({ sessions: [entry()] });
    api.revokeOtherSessions.mockResolvedValue({ revoked: 1 });
    render(<SessionManager signInPath="/sign-in" />);
    await user.click(
      await screen.findByRole("button", { name: "Sign out other sessions" }),
    );
    await user.click(
      screen.getByRole("button", { name: "Yes, sign them out" }),
    );
    await waitFor(() => expect(api.revokeOtherSessions).toHaveBeenCalledOnce());
    expect(
      await screen.findByText("No other sessions are signed in."),
    ).toBeVisible();
  });

  it("shows a failure message when revocation fails", async () => {
    const user = userEvent.setup();
    api.listSessions.mockResolvedValue({ sessions: [entry(), other] });
    api.revokeSession.mockRejectedValue(
      new ApiError({
        status: 404,
        code: "session_not_found",
        title: "t",
        detail: "d",
      }),
    );
    render(<SessionManager signInPath="/sign-in" />);
    await user.click(await screen.findByRole("button", { name: /^Revoke/ }));
    await user.click(screen.getByRole("button", { name: "Yes, sign it out" }));
    expect(await screen.findByRole("alert")).not.toBeEmpty();
  });

  it("redirects to sign-in when the session expired", async () => {
    api.listSessions.mockRejectedValue(
      new ApiError({
        status: 401,
        code: "not_authenticated",
        title: "t",
        detail: "d",
      }),
    );
    render(<SessionManager signInPath="/sign-in?next=/account" />);
    await waitFor(() =>
      expect(router.replace).toHaveBeenCalledWith("/sign-in?next=/account"),
    );
  });

  it("explains a load failure", async () => {
    api.listSessions.mockRejectedValue(new Error("network"));
    render(<SessionManager signInPath="/sign-in" />);
    expect(await screen.findByText(/could not be loaded/)).toBeVisible();
  });
});
