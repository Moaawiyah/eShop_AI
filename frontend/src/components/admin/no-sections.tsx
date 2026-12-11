/** Shown to a back-office account whose role opens no admin page yet (DevOps Operator, until M7). */
export function NoSections() {
  return (
    <section className="mx-auto max-w-xl px-4 py-24 text-center sm:px-6">
      <h1 className="text-title font-semibold">Nothing to show yet</h1>
      <p className="mt-4 text-muted-foreground">
        Your role does not open any back-office pages at the moment.
      </p>
    </section>
  );
}
