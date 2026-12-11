import type { ReactNode } from "react";

/** Page title and optional description for every admin page. */
export function PageHeader({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
}) {
  return (
    <header className="mb-8">
      <h1 className="text-title font-semibold">{title}</h1>
      {children ? (
        <p className="mt-2 max-w-2xl text-muted-foreground">{children}</p>
      ) : null}
    </header>
  );
}

/** Stand-in for a page a later task builds; it shows no data. */
export function ComingSoon({ title }: { title: string }) {
  return (
    <div className="rounded-2xl border border-dashed bg-card px-6 py-12 text-center">
      <h2 className="text-lg font-semibold">{title} is not available yet</h2>
      <p className="mx-auto mt-2 max-w-md text-sm text-muted-foreground">
        This section will be built in an upcoming release.
      </p>
    </div>
  );
}
