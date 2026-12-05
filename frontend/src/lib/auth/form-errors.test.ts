import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";

import { describeFormError, formatWait } from "./form-errors";
import {
  validateChangePassword,
  validateRegister,
  validateSignIn,
} from "./validation";

function apiError(
  status: number,
  code: string,
  extra: Partial<ConstructorParameters<typeof ApiError>[0]> = {},
) {
  return new ApiError({
    status,
    code,
    title: "t",
    detail: "The server detail.",
    ...extra,
  });
}

describe("describeFormError", () => {
  it("maps 422 field errors to inline messages, stripping the body prefix", () => {
    const failure = describeFormError(
      apiError(422, "validation_error", {
        fieldErrors: [
          { field: "body.email", code: "value_error" },
          { field: "display_name", code: "string_too_long" },
          { field: "password", code: "missing" },
        ],
      }),
      "register",
    );
    expect(failure.kind).toBe("validation");
    expect(failure.fields).toEqual({
      email: "This value is not valid.",
      display_name: "This value is too long.",
      password: "This field is required.",
    });
  });

  it("shows the password policy message on the right field per form", () => {
    const error = apiError(422, "password_policy", {
      detail: "The password is too common. Choose a less predictable one.",
    });
    expect(describeFormError(error, "register").fields).toEqual({
      password: error.detail,
    });
    expect(describeFormError(error, "change-password").fields).toEqual({
      new_password: error.detail,
    });
  });

  it("maps a wrong current password to its field", () => {
    const failure = describeFormError(
      apiError(400, "invalid_current_password"),
      "change-password",
    );
    expect(failure.fields.current_password).toBe(
      "The current password is incorrect.",
    );
  });

  it("uses one generic message for a sign-in 401", () => {
    const failure = describeFormError(
      apiError(401, "invalid_credentials", { detail: "No such user x@y.z" }),
      "sign-in",
    );
    expect(failure).toEqual({
      kind: "general",
      summary: "Email or password is incorrect.",
      fields: {},
    });
  });

  it("flags an ended session when changing the password", () => {
    expect(
      describeFormError(apiError(401, "not_authenticated"), "change-password")
        .kind,
    ).toBe("unauthenticated");
  });

  it("includes the Retry-After wait for 429", () => {
    expect(
      describeFormError(
        apiError(429, "rate_limited", { retryAfterSeconds: 90 }),
        "sign-in",
      ).summary,
    ).toBe("Too many attempts. Please try again in 2 minutes.");
    expect(
      describeFormError(
        apiError(429, "rate_limited", { retryAfterSeconds: 30 }),
        "sign-in",
      ).summary,
    ).toBe("Too many attempts. Please try again in 30 seconds.");
    expect(
      describeFormError(apiError(429, "rate_limited"), "sign-in").summary,
    ).toBe("Too many attempts. Please try again later.");
  });

  it("explains a CSRF failure and unavailability without internals", () => {
    expect(
      describeFormError(apiError(403, "csrf_failed"), "sign-in").summary,
    ).toMatch(/Reload the page/);
    for (const status of [503, 502, 0]) {
      expect(
        describeFormError(apiError(status, "service_unavailable"), "sign-in")
          .summary,
      ).toMatch(/temporarily unavailable/);
    }
  });

  it("falls back to a generic message for unknown failures", () => {
    expect(describeFormError(new Error("boom"), "sign-in").summary).toBe(
      "Something went wrong. Please try again.",
    );
    expect(describeFormError(apiError(418, "teapot"), "sign-in").kind).toBe(
      "general",
    );
  });

  it("falls back to a general message for a 422 without field errors", () => {
    expect(
      describeFormError(apiError(422, "validation_error"), "register").kind,
    ).toBe("general");
  });
});

describe("formatWait", () => {
  it("uses singular and plural units", () => {
    expect(formatWait(1)).toBe("1 second");
    expect(formatWait(0)).toBe("1 second");
    expect(formatWait(60)).toBe("1 minute");
    expect(formatWait(61)).toBe("2 minutes");
  });
});

describe("client validation", () => {
  it("requires email and password to sign in", () => {
    expect(validateSignIn({ email: "", password: "" })?.fields).toEqual({
      email: "Enter your email address.",
      password: "Enter your password.",
    });
    expect(validateSignIn({ email: "a@b.co", password: "x" })).toBeNull();
    expect(validateSignIn({ email: "nope", password: "x" })?.fields.email).toBe(
      "Enter a valid email address.",
    );
  });

  it("enforces 12 to 128 characters and no composition rules", () => {
    const base = { email: "a@b.co", display_name: "Ada" };
    expect(
      validateRegister({ ...base, password: "short" })?.fields.password,
    ).toMatch(/at least 12/);
    expect(
      validateRegister({ ...base, password: "a".repeat(129) })?.fields.password,
    ).toMatch(/at most 128/);
    expect(
      validateRegister({ ...base, password: "alllowercaseletters" }),
    ).toBeNull();
    expect(
      validateRegister({ ...base, display_name: " ", password: "a".repeat(12) })
        ?.fields.display_name,
    ).toBe("Enter your name.");
    expect(
      validateRegister({
        ...base,
        display_name: "n".repeat(81),
        password: "a".repeat(12),
      })?.fields.display_name,
    ).toMatch(/at most 80/);
  });

  it("validates both change-password fields", () => {
    expect(
      validateChangePassword({ current_password: "", new_password: "short" })
        ?.fields,
    ).toEqual({
      current_password: "Enter your current password.",
      new_password: "Use at least 12 characters.",
    });
    expect(
      validateChangePassword({
        current_password: "x",
        new_password: "a".repeat(12),
      }),
    ).toBeNull();
  });
});
