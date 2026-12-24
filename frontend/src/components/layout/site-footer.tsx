import Link from "next/link";

import {
  RealworldOnly,
  SyntheticOnly,
} from "@/components/catalog/profile-context";
import {
  NO_AFFILIATION_NOTICE,
  REALWORLD_NOTICE,
} from "@/lib/catalog/profile-text";

const LINKS = [
  { label: "Compare products", href: "/compare" },
  { label: "System status", href: "/status" },
] as const;

export function SiteFooter() {
  return (
    <footer className="mt-12 border-t">
      <div className="mx-auto flex max-w-6xl flex-wrap justify-between gap-x-12 gap-y-6 px-4 py-8 text-sm text-muted-foreground sm:px-6">
        <div className="space-y-2">
          <p className="font-medium text-foreground">eShop_AI</p>
          <p>
            Portfolio demo — all payments are simulated; no real orders are
            placed.
          </p>
          <SyntheticOnly>
            <p>Educational, non-commercial project. All data is synthetic.</p>
          </SyntheticOnly>
          <RealworldOnly>
            <p>{REALWORLD_NOTICE}</p>
            <p>{NO_AFFILIATION_NOTICE}</p>
            <p>Educational, non-commercial project.</p>
          </RealworldOnly>
        </div>
        <nav aria-label="Footer">
          <ul>
            {LINKS.map(({ label, href }) => (
              <li key={href}>
                <Link
                  href={href}
                  className="inline-flex min-h-8 items-center rounded-sm underline-offset-4 hover:text-foreground hover:underline"
                >
                  {label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </div>
    </footer>
  );
}
