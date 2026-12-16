import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Button } from "./button";

describe("Button hover colours", () => {
  it("never fades the primary fill on hover (contrast against the label)", () => {
    render(<Button>Save</Button>);
    const cls = screen.getByRole("button").className;
    expect(cls).not.toContain("hover:bg-primary/80");
    expect(cls).toContain(
      "hover:bg-[color-mix(in_oklch,var(--primary),var(--foreground)_12%)]",
    );
  });

  it("mixes the destructive label toward the foreground in both themes", () => {
    render(<Button variant="destructive">Delete</Button>);
    const cls = screen.getByRole("button").className;
    expect(cls).toContain(
      "dark:text-[color-mix(in_oklch,var(--destructive),var(--foreground)_50%)]",
    );
    expect(cls).toContain(
      "text-[color-mix(in_oklch,var(--destructive),var(--foreground)_30%)]",
    );
    expect(cls).not.toContain("hover:bg-destructive/20");
    expect(cls).toContain("dark:hover:bg-destructive/25");
  });
});
