import {
  CpuIcon,
  GamepadIcon,
  HardDriveIcon,
  HeadphonesIcon,
  LaptopIcon,
  MonitorIcon,
  PlugIcon,
  SmartphoneIcon,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";

import type { CategoryNode } from "@/lib/api/models";

// Icons are presentation only; unknown categories fall back to a generic one.
const ICONS: Record<string, LucideIcon> = {
  "laptops-computers": LaptopIcon,
  "smartphones-tablets": SmartphoneIcon,
  "tvs-monitors": MonitorIcon,
  "gaming-consoles-accessories": GamepadIcon,
  "computer-components": CpuIcon,
  "storage-networking": HardDriveIcon,
  audio: HeadphonesIcon,
};

export function CategoryGrid({
  categories,
}: {
  categories: readonly CategoryNode[];
}) {
  return (
    <ul className="grid grid-cols-1 gap-4 min-[420px]:grid-cols-2 lg:grid-cols-4">
      {categories.map((category) => {
        const Icon = ICONS[category.slug] ?? PlugIcon;
        return (
          <li key={category.slug}>
            <Link
              href={`/c/${encodeURIComponent(category.slug)}`}
              className="group flex h-full items-center gap-4 rounded-2xl border bg-card p-5 text-card-foreground transition-shadow hover:shadow-md"
            >
              <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-accent text-accent-foreground">
                <Icon className="size-5" aria-hidden="true" />
              </span>
              <span className="flex min-w-0 flex-col">
                <span className="font-medium group-hover:underline">
                  {category.name}
                </span>
                <span className="truncate text-sm text-muted-foreground">
                  {category.children.map((child) => child.name).join(", ")}
                </span>
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
