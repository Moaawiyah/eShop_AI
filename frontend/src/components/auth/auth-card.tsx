import type { ReactNode } from "react";

/** Centered card with the page heading, shared by sign-in and register. */
export function AuthCard({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <section
      aria-labelledby="auth-heading"
      className="mx-auto w-full max-w-md px-4 py-10 sm:px-6 sm:py-16"
    >
      <div className="rounded-2xl border bg-card p-6 text-card-foreground shadow-sm sm:p-8">
        <h1 id="auth-heading" className="text-title font-semibold">
          {title}
        </h1>
        <p className="mt-2 mb-6 text-muted-foreground">{description}</p>
        {children}
      </div>
    </section>
  );
}
