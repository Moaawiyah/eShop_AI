import { browserApi } from "@/lib/api/browser-client";
import type {
  PasswordChangeRequest,
  RegisterRequest,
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
  changePassword: (body: PasswordChangeRequest) =>
    browserApi.request<void>("POST", "/api/v1/auth/password", { body }),
};
