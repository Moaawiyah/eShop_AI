import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";

import { MfaPanel } from "./mfa-panel";
import { ReauthProvider } from "./reauth-provider";
import { SignInForm } from "./sign-in-form";

const router = { replace: vi.fn(), refresh: vi.fn(), push: vi.fn() };
const api = vi.hoisted(() => ({
  signIn: vi.fn(),
  mfaStatus: vi.fn(),
  mfaEnroll: vi.fn(),
  mfaConfirm: vi.fn(),
  mfaVerify: vi.fn(),
  mfaDisable: vi.fn(),
  mfaRegenerate: vi.fn(),
  reauthenticate: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/auth/auth-api", () => ({ authApi: api }));

const problem = (status: number, code: string) =>
  new ApiError({ status, code, title: "t", detail: "d" });
const off = {
  enabled: false,
  enrollment_pending: false,
  recovery_codes_remaining: 0,
};
const on = {
  enabled: true,
  enrollment_pending: false,
  recovery_codes_remaining: 8,
};
const CODES = ["AAAA-BBBB-CCCC-DDDD", "EEEE-FFFF-GGGG-HHHH"];

beforeEach(() => {
  vi.clearAllMocks();
});

describe("sign-in with a second factor", () => {
  async function reachCodeStep(user: ReturnType<typeof userEvent.setup>) {
    api.signIn.mockResolvedValue({ user: null, mfa_required: true });
    render(<SignInForm next="/admin" />);
    await user.type(screen.getByLabelText("Email"), "root@example.com");
    await user.type(screen.getByLabelText("Password"), "correct horse battery");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    return screen.findByLabelText("Authentication or recovery code");
  }

  it("asks for a code instead of redirecting, then completes the sign-in", async () => {
    const user = userEvent.setup();
    const field = await reachCodeStep(user);
    expect(router.replace).not.toHaveBeenCalled();
    expect(field).toHaveAttribute("autocomplete", "one-time-code");
    api.mfaVerify.mockResolvedValue({
      user: { email: "a", display_name: "b" },
    });
    await user.type(field, " 123456 ");
    await user.click(
      screen.getByRole("button", { name: "Verify and sign in" }),
    );
    await waitFor(() => expect(api.mfaVerify).toHaveBeenCalledWith("123456"));
    expect(router.replace).toHaveBeenCalledWith("/admin");
  });

  it("accepts a recovery code and reports a wrong code without leaving", async () => {
    const user = userEvent.setup();
    const field = await reachCodeStep(user);
    api.mfaVerify.mockRejectedValue(problem(401, "invalid_mfa_code"));
    await user.type(field, "AAAA-BBBB-CCCC-DDDD");
    await user.click(
      screen.getByRole("button", { name: "Verify and sign in" }),
    );
    expect(
      await screen.findByText(/incorrect or has already been used/),
    ).toBeVisible();
    expect(api.mfaVerify).toHaveBeenCalledWith("AAAA-BBBB-CCCC-DDDD");
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("returns to the password step when the sign-in expired", async () => {
    const user = userEvent.setup();
    const field = await reachCodeStep(user);
    api.mfaVerify.mockRejectedValue(problem(401, "mfa_challenge_expired"));
    await user.type(field, "123456");
    await user.click(
      screen.getByRole("button", { name: "Verify and sign in" }),
    );
    expect(await screen.findByLabelText("Password")).toBeVisible();
  });

  it("requires a code before calling the server", async () => {
    const user = userEvent.setup();
    await reachCodeStep(user);
    await user.click(
      screen.getByRole("button", { name: "Verify and sign in" }),
    );
    expect(api.mfaVerify).not.toHaveBeenCalled();
    expect(screen.getAllByText(/Enter/).length).toBeGreaterThan(0);
  });
});

describe("MfaPanel enrollment", () => {
  it("enrolls, shows the key and the recovery codes once", async () => {
    const user = userEvent.setup();
    api.mfaStatus.mockResolvedValueOnce(off).mockResolvedValue(on);
    api.mfaEnroll.mockResolvedValue({
      secret: "ABCDEFGHIJKLMNOP",
      otpauth_uri: "otpauth://totp/eShop_AI:root?secret=ABCDEFGHIJKLMNOP",
    });
    api.mfaConfirm.mockResolvedValue({ recovery_codes: CODES });
    render(<MfaPanel />);
    await user.type(
      await screen.findByLabelText("Confirm your password to start"),
      "pw",
    );
    await user.click(
      screen.getByRole("button", { name: "Set up two-factor authentication" }),
    );
    expect(await screen.findByText("ABCD EFGH IJKL MNOP")).toBeVisible();
    expect(
      screen.getByRole("link", { name: "open in authenticator app" }),
    ).toHaveAttribute("href", expect.stringMatching(/^otpauth:\/\//));
    await user.type(screen.getByLabelText("Authentication code"), "123456");
    await user.click(screen.getByRole("button", { name: "Activate" }));
    expect(await screen.findByText("AAAA-BBBB-CCCC-DDDD")).toBeVisible();
    expect(screen.getByRole("note")).toHaveTextContent(/shown only once/);
    await user.click(
      screen.getByRole("button", { name: "I have saved these codes" }),
    );
    expect(screen.queryByText("AAAA-BBBB-CCCC-DDDD")).toBeNull();
    expect(screen.queryByText("ABCD EFGH IJKL MNOP")).toBeNull();
    expect(screen.getByText(/Two-factor authentication is on/)).toBeVisible();
  });

  it("shows server-side failures with fixed messages", async () => {
    const user = userEvent.setup();
    api.mfaStatus.mockResolvedValue(off);
    api.mfaEnroll.mockRejectedValue(problem(503, "mfa_not_configured"));
    render(<MfaPanel />);
    await user.type(
      await screen.findByLabelText("Confirm your password to start"),
      "pw",
    );
    await user.click(
      screen.getByRole("button", { name: "Set up two-factor authentication" }),
    );
    expect(
      await screen.findByText(/not available on this server/),
    ).toBeVisible();
  });

  it("copies the recovery codes", async () => {
    const user = userEvent.setup();
    api.mfaStatus.mockResolvedValue(off);
    api.mfaEnroll.mockResolvedValue({
      secret: "ABCDEFGHIJKLMNOP",
      otpauth_uri: "otpauth://x",
    });
    api.mfaConfirm.mockResolvedValue({ recovery_codes: CODES });
    render(<MfaPanel />);
    await user.type(
      await screen.findByLabelText("Confirm your password to start"),
      "pw",
    );
    await user.click(
      screen.getByRole("button", { name: "Set up two-factor authentication" }),
    );
    await user.type(
      await screen.findByLabelText("Authentication code"),
      "123456",
    );
    await user.click(screen.getByRole("button", { name: "Activate" }));
    await user.click(await screen.findByRole("button", { name: "Copy codes" }));
    expect(
      await screen.findByText(/Copied to the clipboard|Copying failed/),
    ).toBeVisible();
  });
});

describe("MfaPanel management and re-authentication", () => {
  function renderManaged() {
    api.mfaStatus.mockResolvedValue(on);
    return render(
      <ReauthProvider>
        <MfaPanel />
      </ReauthProvider>,
    );
  }

  it("turns MFA off with the password and a code", async () => {
    const user = userEvent.setup();
    api.mfaDisable.mockResolvedValue(undefined);
    renderManaged();
    expect(await screen.findByText(/Recovery codes left: 8/)).toBeVisible();
    await user.type(screen.getByLabelText("Password"), "pw");
    await user.type(
      screen.getByLabelText("Authentication or recovery code", {
        selector: "#mfa-off-code",
      }),
      "123456",
    );
    await user.click(screen.getByRole("button", { name: "Turn off" }));
    await waitFor(() =>
      expect(api.mfaDisable).toHaveBeenCalledWith("pw", "123456"),
    );
  });

  it("prompts for the password on reauthentication_required and retries", async () => {
    const user = userEvent.setup();
    api.mfaDisable
      .mockRejectedValueOnce(problem(403, "reauthentication_required"))
      .mockResolvedValueOnce(undefined);
    api.reauthenticate.mockResolvedValue(undefined);
    renderManaged();
    await user.type(await screen.findByLabelText("Password"), "pw");
    await user.type(
      screen.getByLabelText("Authentication or recovery code", {
        selector: "#mfa-off-code",
      }),
      "123456",
    );
    await user.click(screen.getByRole("button", { name: "Turn off" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Confirm it is you");
    await user.type(
      screen.getByLabelText("Password", { selector: "#reauth-proof" }),
      "again",
    );
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() =>
      expect(api.reauthenticate).toHaveBeenCalledWith({ password: "again" }),
    );
    await waitFor(() => expect(api.mfaDisable).toHaveBeenCalledTimes(2));
  });

  it("asks for a code to regenerate, re-authenticates and retries with the same code", async () => {
    const user = userEvent.setup();
    api.mfaRegenerate
      .mockRejectedValueOnce(problem(403, "reauthentication_required"))
      .mockResolvedValueOnce({ recovery_codes: CODES });
    api.reauthenticate.mockResolvedValue(undefined);
    renderManaged();
    await user.click(
      await screen.findByRole("button", { name: "Regenerate recovery codes" }),
    );
    expect(api.mfaRegenerate).not.toHaveBeenCalled(); // a code is required first
    expect(await screen.findByText("Enter a current code.")).toBeVisible();
    await user.type(
      document.getElementById("mfa-regen-code") as HTMLElement,
      "123456",
    );
    await user.click(
      screen.getByRole("button", { name: "Regenerate recovery codes" }),
    );
    await screen.findByRole("alertdialog");
    await user.type(
      screen.getByLabelText("Password", { selector: "#reauth-proof" }),
      "again",
    );
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("EEEE-FFFF-GGGG-HHHH")).toBeVisible();
    expect(api.mfaRegenerate).toHaveBeenNthCalledWith(1, "123456");
    expect(api.mfaRegenerate).toHaveBeenNthCalledWith(2, "123456");
  });

  it("can re-authenticate with a code, and cancelling surfaces the error", async () => {
    const user = userEvent.setup();
    api.mfaRegenerate.mockRejectedValue(
      problem(403, "reauthentication_required"),
    );
    api.reauthenticate.mockRejectedValueOnce(problem(400, "invalid_mfa_code"));
    renderManaged();
    await user.type(
      await screen.findByLabelText("Authentication or recovery code", {
        selector: "#mfa-regen-code",
      }),
      "123456",
    );
    await user.click(
      screen.getByRole("button", { name: "Regenerate recovery codes" }),
    );
    await screen.findByRole("alertdialog");
    await user.click(
      screen.getByRole("button", { name: "Use a code instead" }),
    );
    await user.type(
      screen.getByLabelText("Authentication or recovery code", {
        selector: "#reauth-proof",
      }),
      "000000",
    );
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(
      await screen.findByText(/incorrect or has already been used/),
    ).toBeVisible();
    expect(api.reauthenticate).toHaveBeenCalledWith({ code: "000000" });
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.mfaRegenerate).toHaveBeenCalledTimes(1);
  });

  it("shows regenerated codes once", async () => {
    const user = userEvent.setup();
    api.mfaRegenerate.mockResolvedValue({ recovery_codes: CODES });
    renderManaged();
    await user.type(
      await screen.findByLabelText("Authentication or recovery code", {
        selector: "#mfa-regen-code",
      }),
      "123456",
    );
    await user.click(
      screen.getByRole("button", { name: "Regenerate recovery codes" }),
    );
    expect(await screen.findByText("EEEE-FFFF-GGGG-HHHH")).toBeVisible();
  });

  it("explains a load failure", async () => {
    api.mfaStatus.mockRejectedValue(new Error("network"));
    render(<MfaPanel />);
    expect(await screen.findByText(/could not be loaded/)).toBeVisible();
  });
});
