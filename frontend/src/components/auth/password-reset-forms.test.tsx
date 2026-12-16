import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";

import { ForgotPasswordForm } from "./forgot-password-form";
import { ResetPasswordForm } from "./reset-password-form";

const api = vi.hoisted(() => ({
  requestPasswordReset: vi.fn(),
  confirmPasswordReset: vi.fn(),
}));
vi.mock("@/lib/auth/auth-api", () => ({ authApi: api }));

const TOKEN = "A".repeat(43);
const GOOD = "a brand new passphrase 42";

function problem(status: number, code: string, detail = "d") {
  return new ApiError({ status, code, title: "t", detail });
}

function setHash(hash: string) {
  window.history.replaceState(null, "", `/reset-password${hash}`);
}

beforeEach(() => {
  vi.clearAllMocks();
});
afterEach(() => setHash(""));

describe("ForgotPasswordForm", () => {
  it("validates the email before calling the API", async () => {
    const user = userEvent.setup();
    render(<ForgotPasswordForm />);
    await user.click(screen.getByRole("button", { name: "Send reset link" }));
    expect(screen.getByLabelText("Email")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(api.requestPasswordReset).not.toHaveBeenCalled();
  });

  it("shows the same generic confirmation whatever the address", async () => {
    api.requestPasswordReset.mockResolvedValue({ message: "m" });
    const user = userEvent.setup();
    render(<ForgotPasswordForm />);
    await user.type(screen.getByLabelText("Email"), "nobody@example.com");
    await user.click(screen.getByRole("button", { name: "Send reset link" }));
    expect(
      await screen.findByText(/If an account exists for that address/),
    ).toBeInTheDocument();
    expect(api.requestPasswordReset).toHaveBeenCalledWith({
      email: "nobody@example.com",
    });
    expect(
      screen.getByRole("link", { name: "Back to sign in" }),
    ).toHaveAttribute("href", "/sign-in");
  });

  it("explains a rate limit with the wait and keeps the form", async () => {
    api.requestPasswordReset.mockRejectedValue(
      new ApiError({
        status: 429,
        code: "rate_limited",
        title: "t",
        detail: "d",
        retryAfterSeconds: 120,
      }),
    );
    const user = userEvent.setup();
    render(<ForgotPasswordForm />);
    await user.type(screen.getByLabelText("Email"), "ada@example.com");
    await user.click(screen.getByRole("button", { name: "Send reset link" }));
    expect(
      await screen.findByText(
        "Too many attempts. Please try again in 2 minutes.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Send reset link" }),
    ).toBeEnabled();
  });

  it("shows a general error when the service is down", async () => {
    api.requestPasswordReset.mockRejectedValue(problem(503, "unavailable"));
    const user = userEvent.setup();
    render(<ForgotPasswordForm />);
    await user.type(screen.getByLabelText("Email"), "ada@example.com");
    await user.click(screen.getByRole("button", { name: "Send reset link" }));
    expect(
      await screen.findByText(/temporarily unavailable/),
    ).toBeInTheDocument();
  });
});

describe("ResetPasswordForm", () => {
  it("reads the token from the fragment and removes it from the address bar", async () => {
    setHash(`#token=${TOKEN}`);
    render(<ResetPasswordForm />);
    expect(await screen.findByLabelText("New password")).toHaveAttribute(
      "autocomplete",
      "new-password",
    );
    expect(window.location.hash).toBe("");
  });

  it("offers a new link when the token is missing or malformed", async () => {
    setHash("#token=short");
    render(<ResetPasswordForm />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "invalid or has expired",
    );
    expect(
      screen.getByRole("link", { name: "Request a new link" }),
    ).toHaveAttribute("href", "/forgot-password");
  });

  it("enforces the password length before calling the API", async () => {
    setHash(`#token=${TOKEN}`);
    const user = userEvent.setup();
    render(<ResetPasswordForm />);
    await user.type(await screen.findByLabelText("New password"), "short");
    await user.click(screen.getByRole("button", { name: "Set new password" }));
    expect(screen.getByLabelText("New password")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(api.confirmPasswordReset).not.toHaveBeenCalled();
  });

  it("submits the token and password and confirms", async () => {
    api.confirmPasswordReset.mockResolvedValue(undefined);
    setHash(`#token=${TOKEN}`);
    const user = userEvent.setup();
    render(<ResetPasswordForm />);
    await user.type(await screen.findByLabelText("New password"), GOOD);
    await user.click(screen.getByRole("button", { name: "Set new password" }));
    await waitFor(() =>
      expect(api.confirmPasswordReset).toHaveBeenCalledWith({
        token: TOKEN,
        new_password: GOOD,
      }),
    );
    expect(await screen.findByText("Password changed")).toBeInTheDocument();
  });

  it("shows the policy message from the server and keeps the form", async () => {
    api.confirmPasswordReset.mockRejectedValue(
      problem(422, "password_policy", "The password is too common."),
    );
    setHash(`#token=${TOKEN}`);
    const user = userEvent.setup();
    render(<ResetPasswordForm />);
    await user.type(await screen.findByLabelText("New password"), GOOD);
    await user.click(screen.getByRole("button", { name: "Set new password" }));
    expect(
      await screen.findAllByText("The password is too common."),
    ).not.toHaveLength(0);
    expect(screen.getByLabelText("New password")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
  });

  it("explains an expired or used link", async () => {
    api.confirmPasswordReset.mockRejectedValue(
      problem(400, "invalid_reset_token"),
    );
    setHash(`#token=${TOKEN}`);
    const user = userEvent.setup();
    render(<ResetPasswordForm />);
    await user.type(await screen.findByLabelText("New password"), GOOD);
    await user.click(screen.getByRole("button", { name: "Set new password" }));
    expect(
      await screen.findByText(/invalid or has expired. Request a new one/),
    ).toBeInTheDocument();
  });
});
