import Image from "next/image";

import { isDepartment } from "@/lib/catalog/category-tint";

/** Decorative drawing of a department; nothing for a category without one. */
export function CategoryArt({
  slug,
  className,
}: {
  slug: string | undefined;
  className?: string;
}) {
  if (!isDepartment(slug)) return null;
  return (
    <Image
      src={`/demo/placeholders/${slug}.svg`}
      alt=""
      width={400}
      height={300}
      // Small static SVGs; the optimizer does not process SVG.
      unoptimized
      className={className}
    />
  );
}
