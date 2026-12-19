import { Card } from "@astryxdesign/core/Card";
import { Heading } from "@astryxdesign/core/Heading";

import type { CategoryRef } from "@/lib/api/models";
import { categoryTint } from "@/lib/catalog/category-tint";

import { CategoryArt } from "./category-art";

/** Title of a category page, in the colour of its department (the first item of the path). */
export function CategoryBanner({
  name,
  path,
}: {
  name: string;
  path: readonly CategoryRef[];
}) {
  const department = path[0]?.slug;
  return (
    <Card
      variant={categoryTint(department)}
      padding={0}
      className="flex min-h-28 items-center justify-between gap-4 overflow-hidden pl-5 sm:min-h-36 sm:pl-8"
    >
      <Heading level={1} type="display-2" textWrap="balance">
        {name}
      </Heading>
      <CategoryArt
        slug={department}
        className="h-28 w-auto shrink-0 max-sm:-mr-6 sm:h-36"
      />
    </Card>
  );
}
