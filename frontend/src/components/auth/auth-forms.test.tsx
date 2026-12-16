import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";

import { ChangePasswordForm } from "./change-password-form";
import { RegisterForm } from "./register-form";
import { SignInForm } from "./sign-in-form";

const router = { replace: vi.fn(), refresh: vi.fn(), push: vi.fn() };
const api = vi.hoisted(() => ({
  register: vi.fn(),
  signIn: vi.fn(),
  signOut: vi.fn(),
  changePassword: vi.fn(),
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/auth/auth-api", () => ({ authApi: api }));

const GOOD_PASSWORD = "correct horse battery";

function problem(
  status: number,
  code: string,
  extra: Partial<ConstructorParameters<typeof ApiError>[0]> = {},
) {
  return new ApiError({ status, code, title: "t", detail: "d", ...extra });
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("SignInForm", () => {
  it("labels fields and sets autocomplete attributes", () => {
    render(<SignInForm next="/account" />);
    expect(screen.getByLabelText("Email")).toHaveAttribute(
      "autocomplete",
      "email",
    );
    expect(screen.getByLabelText("Password")).toHaveAttribute(
      "autocomplete",
      "current-password",
    );
    expect(screen.getByLabelText("Password")).toHaveAttribute(
      "type",
      "password",
    );
  });

  it("links to the password reset page", () => {
    render(<SignInForm next="/account" />);
    expect(
      screen.getByRole("link", { name: "Forgot your password?" }),
    ).toHaveAttribute("href", "/forgot-password");
  });

  it("shows inline errors, marks fields invalid and focuses the first", async () => {
    const user = userEvent.setup();
    render(<SignInForm next="/account" />);
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    const email = screen.getByLabelText("Email");
    expect(email).toHaveAttribute("aria-invalid", "true");
    expect(email).toHaveAccessibleDescription("Enter your email address.");
    expect(screen.getByLabelText("Password")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(email).toHaveFocus();
    expect(
      screen.getByText("Please correct the highlighted fields."),
    ).toBeInTheDocument();
    expect(api.signIn).not.toHaveBeenCalled();
  });

  it("signs in, refreshes server state and redirects to next", async () => {
    api.signIn.mockResolvedValue({ user: { email: "a@b.co" } });
    const user = userEvent.setup();
    render(<SignInForm next="/compare" />);
    await user.type(screen.getByLabelText("Email"), "a@b.co");
    await user.type(screen.getByLabelText("Password"), "pw");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() =>
      expect(router.replace).toHaveBeenCalledWith("/compare"),
    );
    expect(router.refresh).toHaveBeenCalled();
    expect(api.signIn).toHaveBeenCalledWith({
      email: "a@b.co",
      password: "pw",
    });
    // Stays locked while navigating: no double submit.
    expect(screen.getByRole("button", { name: "Signing in…" })).toBeDisabled();
  });

  it("shows one generic message for a 401 and re-enables the form", async () => {
    api.signIn.mockRejectedValue(problem(401, "invalid_credentials"));
    const user = userEvent.setup();
    render(<SignInForm next="/account" />);
    await user.type(screen.getByLabelText("Email"), "a@b.co");
    await user.type(screen.getByLabelText("Password"), "wrong");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    const message = await screen.findByText("Email or password is incorrect.");
    expect(message).toHaveFocus();
    expect(message.closest("[aria-live]")).toHaveAttribute(
      "aria-live",
      "assertive",
    );
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("shows the wait time from Retry-After on 429", async () => {
    api.signIn.mockRejectedValue(
      problem(429, "rate_limited", { retryAfterSeconds: 120 }),
    );
    const user = userEvent.setup();
    render(<SignInForm next="/account" />);
    await user.type(screen.getByLabelText("Email"), "a@b.co");
    await user.type(screen.getByLabelText("Password"), "pw");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(
      await screen.findByText(
        "Too many attempts. Please try again in 2 minutes.",
      ),
    ).toBeInTheDocument();
  });

  it("shows a friendly unavailable message on 503", async () => {
    api.signIn.mockRejectedValue(problem(503, "service_unavailable"));
    const user = userEvent.setup();
    render(<SignInForm next="/account" />);
    await user.type(screen.getByLabelText("Email"), "a@b.co");
    await user.type(screen.getByLabelText("Password"), "pw");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(
      await screen.findByText(/temporarily unavailable/),
    ).toBeInTheDocument();
  });

  it("toggles password visibility with an accessible pressed state", async () => {
    const user = userEvent.setup();
    render(<SignInForm next="/account" />);
    const toggle = screen.getByRole("button", { name: "Show password" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    await user.click(toggle);
    expect(screen.getByLabelText("Password")).toHaveAttribute("type", "text");
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    await user.click(toggle);
    expect(screen.getByLabelText("Password")).toHaveAttribute(
      "type",
      "password",
    );
  });

  it("ignores a second submit while the first is pending", async () => {
    let resolve: (value: unknown) => void = () => undefined;
    api.signIn.mockReturnValue(new Promise((r) => (resolve = r)));
    const user = userEvent.setup();
    render(<SignInForm next="/account" />);
    await user.type(screen.getByLabelText("Email"), "a@b.co");
    await user.type(screen.getByLabelText("Password"), "pw");
    await user.keyboard("{Enter}");
    await user.keyboard("{Enter}");
    expect(api.signIn).toHaveBeenCalledTimes(1);
    resolve({});
  });
});

describe("RegisterForm", () => {
  it("labels fields with the right autocomplete values and shows requirements", () => {
    render(<RegisterForm />);
    expect(screen.getByLabelText("Name")).toHaveAttribute(
      "autocomplete",
      "name",
    );
    expect(screen.getByLabelText("Email")).toHaveAttribute(
      "autocomplete",
      "email",
    );
    const password = screen.getByLabelText("Password");
    expect(password).toHaveAttribute("autocomplete", "new-password");
    expect(password).toHaveAccessibleDescription(/12 to 128 characters/);
  });

  it("rejects a short password locally and links the error to the field", async () => {
    const user = userEvent.setup();
    render(<RegisterForm />);
    await user.type(screen.getByLabelText("Name"), "Ada");
    await user.type(screen.getByLabelText("Email"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), "short");
    await user.click(screen.getByRole("button", { name: "Create account" }));

    const password = screen.getByLabelText("Password");
    expect(password).toHaveAttribute("aria-invalid", "true");
    expect(password).toHaveAccessibleDescription(/Use at least 12 characters/);
    expect(password).toHaveFocus();
    expect(api.register).not.toHaveBeenCalled();
  });

  it("maps server 422 field errors onto the fields", async () => {
    api.register.mockRejectedValue(
      problem(422, "validation_error", {
        fieldErrors: [{ field: "body.email", code: "value_error" }],
      }),
    );
    const user = userEvent.setup();
    render(<RegisterForm />);
    await user.type(screen.getByLabelText("Name"), "Ada");
    await user.type(screen.getByLabelText("Email"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), GOOD_PASSWORD);
    await user.click(screen.getByRole("button", { name: "Create account" }));

    const email = await screen.findByLabelText("Email");
    await waitFor(() => expect(email).toHaveAttribute("aria-invalid", "true"));
    expect(email).toHaveAccessibleDescription("This value is not valid.");
    expect(email).toHaveFocus();
  });

  it("shows the password policy message from the server", async () => {
    api.register.mockRejectedValue(
      problem(422, "password_policy", {
        detail: "The password is too common. Choose a less predictable one.",
      }),
    );
    const user = userEvent.setup();
    render(<RegisterForm />);
    await user.type(screen.getByLabelText("Name"), "Ada");
    await user.type(screen.getByLabelText("Email"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), "password1234");
    await user.click(screen.getByRole("button", { name: "Create account" }));

    expect(
      await screen.findByText(/The password is too common/),
    ).toBeInTheDocument();
  });

  it("shows a neutral confirmation that never mentions an existing account", async () => {
    api.register.mockResolvedValue({ message: "ok" });
    const user = userEvent.setup();
    render(<RegisterForm />);
    await user.type(screen.getByLabelText("Name"), "Ada");
    await user.type(screen.getByLabelText("Email"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), GOOD_PASSWORD);
    await user.click(screen.getByRole("button", { name: "Create account" }));

    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent(
      "If this email can be used, your account is ready — sign in to continue.",
    );
    expect(status).not.toHaveTextContent(/already|exists|taken/i);
    expect(screen.getByRole("link", { name: "Go to sign in" })).toHaveAttribute(
      "href",
      "/sign-in",
    );
    expect(api.register).toHaveBeenCalledWith({
      email: "ada@example.com",
      display_name: "Ada",
      password: GOOD_PASSWORD,
    });
  });
});

describe("ChangePasswordForm", () => {
  async function fill(user: ReturnType<typeof userEvent.setup>) {
    await user.type(screen.getByLabelText("Current password"), "old password!");
    await user.type(screen.getByLabelText("New password"), GOOD_PASSWORD);
    await user.click(screen.getByRole("button", { name: "Change password" }));
  }

  it("uses current-password and new-password autocomplete", () => {
    render(<ChangePasswordForm />);
    expect(screen.getByLabelText("Current password")).toHaveAttribute(
      "autocomplete",
      "current-password",
    );
    expect(screen.getByLabelText("New password")).toHaveAttribute(
      "autocomplete",
      "new-password",
    );
  });

  it("confirms the change, mentions other sessions and clears the fields", async () => {
    api.changePassword.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<ChangePasswordForm />);
    await fill(user);

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Other devices and browsers were signed out.",
    );
    expect(api.changePassword).toHaveBeenCalledWith({
      current_password: "old password!",
      new_password: GOOD_PASSWORD,
    });
    expect(screen.getByLabelText("Current password")).toHaveValue("");
    expect(screen.getByLabelText("New password")).toHaveValue("");
  });

  it("shows a wrong current password on its field", async () => {
    api.changePassword.mockRejectedValue(
      problem(400, "invalid_current_password"),
    );
    const user = userEvent.setup();
    render(<ChangePasswordForm />);
    await fill(user);

    const current = screen.getByLabelText("Current password");
    await waitFor(() =>
      expect(current).toHaveAttribute("aria-invalid", "true"),
    );
    expect(current).toHaveAccessibleDescription(
      "The current password is incorrect.",
    );
    expect(current).toHaveFocus();
    expect(screen.queryByText(/signed out/)).not.toBeInTheDocument();
  });

  it("validates the new password length without calling the API", async () => {
    const user = userEvent.setup();
    render(<ChangePasswordForm />);
    await user.type(screen.getByLabelText("Current password"), "old");
    await user.type(screen.getByLabelText("New password"), "tiny");
    await user.click(screen.getByRole("button", { name: "Change password" }));

    expect(screen.getByLabelText("New password")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(api.changePassword).not.toHaveBeenCalled();
  });

  it("redirects to sign-in when the session has ended", async () => {
    api.changePassword.mockRejectedValue(problem(401, "not_authenticated"));
    const user = userEvent.setup();
    render(<ChangePasswordForm />);
    await fill(user);

    await waitFor(() =>
      expect(router.replace).toHaveBeenCalledWith("/sign-in?next=/account"),
    );
  });

  it("shows the rate-limit wait on 429", async () => {
    api.changePassword.mockRejectedValue(
      problem(429, "rate_limited", { retryAfterSeconds: 45 }),
    );
    const user = userEvent.setup();
    render(<ChangePasswordForm />);
    await fill(user);

    expect(
      await screen.findByText(
        "Too many attempts. Please try again in 45 seconds.",
      ),
    ).toBeInTheDocument();
  });
});
