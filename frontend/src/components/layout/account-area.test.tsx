import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";

import { AccountAreaView } from "./account-area";

const router = { replace: vi.fn(), refresh: vi.fn() };
const api = vi.hoisted(() => ({ signOut: vi.fn() }));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/auth/auth-api", () => ({ authApi: api }));
vi.mock("@/lib/auth/session", () => ({ getSession: vi.fn() }));

beforeEach(() => {
  vi.clearAllMocks();
});

const signedIn = {
  authenticated: true,
  user: { email: "ada@example.com", display_name: "Ada <b>Lovelace</b>" },
};

describe("AccountAreaView", () => {
  it("offers sign in and register when signed out", () => {
    render(<AccountAreaView session={{ authenticated: false, user: null }} />);
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/sign-in",
    );
    expect(screen.getByRole("link", { name: "Register" })).toHaveAttribute(
      "href",
      "/register",
    );
  });

  it("shows signed-out links when the session could not be read", () => {
    render(<AccountAreaView session={null} />);
    expect(screen.getByRole("link", { name: "Sign in" })).toBeInTheDocument();
  });

  it("shows the display name as plain text with an account menu", async () => {
    const user = userEvent.setup();
    render(<AccountAreaView session={signedIn} />);

    expect(
      screen.queryByRole("link", { name: "Sign in" }),
    ).not.toBeInTheDocument();
    const trigger = screen.getByRole("button", {
      name: "Account menu for Ada <b>Lovelace</b>",
    });
    expect(trigger.querySelector("b")).toBeNull(); // escaped, never HTML
    await user.click(trigger);
    expect(screen.getByRole("menuitem", { name: "Account" })).toHaveAttribute(
      "href",
      "/account",
    );
    expect(
      screen.getByRole("menuitem", { name: "Sign out" }),
    ).toBeInTheDocument();
  });

  it("signs out through the API, then refreshes server state", async () => {
    api.signOut.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<AccountAreaView session={signedIn} />);
    await user.click(screen.getByRole("button", { name: /Account menu/ }));
    await user.click(screen.getByRole("menuitem", { name: "Sign out" }));

    await waitFor(() => expect(router.refresh).toHaveBeenCalled());
    expect(api.signOut).toHaveBeenCalledTimes(1);
    expect(router.replace).toHaveBeenCalledWith("/");
  });

  it("reports a failed sign-out and still refreshes", async () => {
    api.signOut.mockRejectedValue(
      new ApiError({ status: 503, code: "x", title: "t", detail: "d" }),
    );
    const user = userEvent.setup();
    render(<AccountAreaView session={signedIn} />);
    await user.click(screen.getByRole("button", { name: /Account menu/ }));
    await user.click(screen.getByRole("menuitem", { name: "Sign out" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not sign out",
    );
    expect(router.replace).not.toHaveBeenCalled();
    expect(router.refresh).toHaveBeenCalled();
  });
});
