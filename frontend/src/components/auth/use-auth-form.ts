"use client";

import { useForm, type FormOptions } from "@/components/forms/use-form";
import { describeFormError, type FormContext } from "@/lib/auth/form-errors";

type AuthFormOptions<V> = Omit<FormOptions<V>, "describe"> & {
  context: FormContext;
};

/** The shared form flow with the identity error messages of `context`. */
export function useAuthForm<V>({ context, ...options }: AuthFormOptions<V>) {
  return useForm<V>({
    ...options,
    describe: (error) => describeFormError(error, context),
  });
}
