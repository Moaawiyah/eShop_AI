import type { FormFailure } from "./form-errors";

export const PASSWORD_MIN = 12;
export const PASSWORD_MAX = 128;
export const DISPLAY_NAME_MAX = 80;
export const PASSWORD_REQUIREMENTS = `Use ${PASSWORD_MIN} to ${PASSWORD_MAX} characters. There are no other rules: a long phrase works well. Common passwords are not accepted.`;

const EMAIL = /^[^\s@]+@[^\s@]+$/;
const SUMMARY = "Please correct the highlighted fields.";

type Fields = Record<string, string>;

function result(fields: Fields): FormFailure | null {
  return Object.keys(fields).length === 0
    ? null
    : { kind: "validation", summary: SUMMARY, fields };
}

function checkEmail(email: string, fields: Fields): void {
  if (email.trim() === "") fields.email = "Enter your email address.";
  else if (!EMAIL.test(email.trim())) {
    fields.email = "Enter a valid email address.";
  }
}

function checkNewPassword(value: string, name: string, fields: Fields): void {
  if (value.length < PASSWORD_MIN) {
    fields[name] = `Use at least ${PASSWORD_MIN} characters.`;
  } else if (value.length > PASSWORD_MAX) {
    fields[name] = `Use at most ${PASSWORD_MAX} characters.`;
  }
}

export function validateSignIn(v: {
  email: string;
  password: string;
}): FormFailure | null {
  const fields: Fields = {};
  checkEmail(v.email, fields);
  if (v.password === "") fields.password = "Enter your password.";
  return result(fields);
}

export function validateRegister(v: {
  email: string;
  display_name: string;
  password: string;
}): FormFailure | null {
  const fields: Fields = {};
  checkEmail(v.email, fields);
  const name = v.display_name.trim();
  if (name === "") fields.display_name = "Enter your name.";
  else if (name.length > DISPLAY_NAME_MAX) {
    fields.display_name = `Use at most ${DISPLAY_NAME_MAX} characters.`;
  }
  checkNewPassword(v.password, "password", fields);
  return result(fields);
}

export function validateChangePassword(v: {
  current_password: string;
  new_password: string;
}): FormFailure | null {
  const fields: Fields = {};
  if (v.current_password === "") {
    fields.current_password = "Enter your current password.";
  }
  checkNewPassword(v.new_password, "new_password", fields);
  return result(fields);
}

export function validateForgotPassword(v: {
  email: string;
}): FormFailure | null {
  const fields: Fields = {};
  checkEmail(v.email, fields);
  return result(fields);
}

export function validateResetPassword(v: {
  new_password: string;
}): FormFailure | null {
  const fields: Fields = {};
  checkNewPassword(v.new_password, "new_password", fields);
  return result(fields);
}
