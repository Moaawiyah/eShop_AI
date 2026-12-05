"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import { type FormFailure } from "@/lib/auth/form-errors";

export type FormOptions<V> = {
  /** Maps a failed submit to what the form shows (messages are fixed strings). */
  describe: (error: unknown) => FormFailure;
  read: (data: FormData) => V;
  validate: (values: V) => FormFailure | null;
  /** Resolve with `"keep-pending"` when navigation follows, so no resubmit. */
  submit: (values: V, form: HTMLFormElement) => Promise<void | "keep-pending">;
  /** The session ended while submitting. */
  onUnauthenticated?: () => void;
};

export type FormState = {
  failure: FormFailure | null;
  pending: boolean;
};

export type FormBindings = {
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
};

/**
 * Shared submit flow (sign-in, checkout, addresses): client validation, one request at a time, error mapping
 * and focus on the first invalid field (or the summary when none). Values are
 * read from the form on submit and never kept in state or storage.
 */
export function useForm<V>(
  options: FormOptions<V>,
): readonly [FormState, FormBindings] {
  const formRef = useRef<HTMLFormElement | null>(null);
  const [failure, setFailure] = useState<FormFailure | null>(null);
  const [pending, setPending] = useState(false);
  const lock = useRef(false);
  const latest = useRef(options);
  useEffect(() => {
    latest.current = options;
  });

  useEffect(() => {
    if (!failure) return;
    // First invalid field, else the summary (marked `data-error-summary`).
    const form = formRef.current;
    (
      form?.querySelector<HTMLElement>('[aria-invalid="true"]') ??
      form?.querySelector<HTMLElement>("[data-error-summary]")
    )?.focus();
  }, [failure]);

  function onSubmit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    formRef.current = event.currentTarget;
    if (lock.current) return;
    const { read, validate, submit, describe, onUnauthenticated } =
      latest.current;
    const values = read(new FormData(event.currentTarget));
    const invalid = validate(values);
    if (invalid) {
      setFailure(invalid);
      return;
    }
    lock.current = true;
    setPending(true);
    setFailure(null);
    submit(values, event.currentTarget)
      .then((outcome) => {
        if (outcome !== "keep-pending") release();
      })
      .catch((error: unknown) => {
        const described = describe(error);
        if (described.kind === "unauthenticated") onUnauthenticated?.();
        setFailure(described);
        release();
      });
  }

  function release(): void {
    lock.current = false;
    setPending(false);
  }

  return [{ failure, pending }, { onSubmit }];
}
