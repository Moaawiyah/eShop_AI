import { browserApi } from "@/lib/api/browser-client";
import type {
  PasswordChangeRequest,
  PasswordResetConfirmRequest,
  PasswordResetRequest,
  PasswordResetRequestResponse,
  MfaEnrollment,
  MfaRecoveryCodes,
  RegisterRequest,
  RevokeOthersResult,
  RegisterResponse,
  SignInRequest,
  SignInResponse,
} from "@/lib/api/models";

/** Browser-side identity calls; the client adds the CSRF token. */
export const authApi = {
  register: (body: RegisterRequest) =>
    browserApi.request<RegisterResponse>("POST", "/api/v1/auth/register", {
      body,
    }),
  signIn: (body: SignInRequest) =>
    browserApi.request<SignInResponse>("POST", "/api/v1/auth/sign-in", {
      body,
    }),
  signOut: () => browserApi.request<void>("POST", "/api/v1/auth/sign-out"),
  listSessions: () => browserApi.get("/api/v1/auth/sessions"),
  revokeSession: (id: string) =>
    browserApi.request<void>(
      "DELETE",
      `/api/v1/auth/sessions/${encodeURIComponent(id)}`,
    ),
  revokeOtherSessions: () =>
    browserApi.request<RevokeOthersResult>(
      "POST",
      "/api/v1/auth/sessions/revoke-others",
    ),
  mfaStatus: () => browserApi.get("/api/v1/auth/mfa"),
  mfaEnroll: (password: string) =>
    browserApi.request<MfaEnrollment>("POST", "/api/v1/auth/mfa/enroll", {
      body: { password },
    }),
  mfaConfirm: (code: string) =>
    browserApi.request<MfaRecoveryCodes>("POST", "/api/v1/auth/mfa/confirm", {
      body: { code },
    }),
  mfaVerify: (code: string) =>
    browserApi.request<SignInResponse>("POST", "/api/v1/auth/mfa/verify", {
      body: { code },
    }),
  mfaDisable: (password: string, code: string) =>
    browserApi.request<void>("POST", "/api/v1/auth/mfa/disable", {
      body: { password, code },
    }),
  mfaRegenerate: (code: string) =>
    browserApi.request<MfaRecoveryCodes>(
      "POST",
      "/api/v1/auth/mfa/recovery-codes",
      { body: { code } },
    ),
  reauthenticate: (proof: { password: string } | { code: string }) =>
    browserApi.request<void>("POST", "/api/v1/auth/reauthenticate", {
      body: proof,
    }),
  requestPasswordReset: (body: PasswordResetRequest) =>
    browserApi.request<PasswordResetRequestResponse>(
      "POST",
      "/api/v1/auth/password-reset/request",
      { body },
    ),
  confirmPasswordReset: (body: PasswordResetConfirmRequest) =>
    browserApi.request<void>("POST", "/api/v1/auth/password-reset/confirm", {
      body,
    }),
  changePassword: (body: PasswordChangeRequest) =>
    browserApi.request<void>("POST", "/api/v1/auth/password", { body }),
};
