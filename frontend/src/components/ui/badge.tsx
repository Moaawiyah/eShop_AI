import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "cn";

const badgeVariants = cva(
  "inline-flex w-fit shrink-0 items-center justify-center gap-1 rounded-full border border-transparent px-2 py-0.5 text-xs font-medium whitespace-nowrap [&>svg]:size-3 [&>svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground",
        secondary: "bg-secondary text-secondary-foreground",
        outline: "border-border text-foreground",
        success:
          "bg-[oklch(0.94_0.05_155)] text-[oklch(0.32_0.08_155)] dark:bg-[oklch(0.3_0.06_155)] dark:text-[oklch(0.9_0.08_155)]",
        warning:
          "bg-[oklch(0.95_0.06_85)] text-[oklch(0.38_0.08_70)] dark:bg-[oklch(0.32_0.06_80)] dark:text-[oklch(0.92_0.08_85)]",
        muted: "bg-muted text-muted-foreground",
      },
    },
    defaultVariants: { variant: "default" },
  },
);

function Badge({
  className,
  variant,
  ...props
}: React.ComponentProps<"span"> & VariantProps<typeof badgeVariants>) {
  return (
    <span
      data-slot="badge"
      className={cn(badgeVariants({ variant }), className)}
      {...props}
    />
  );
}

export { Badge, badgeVariants };
