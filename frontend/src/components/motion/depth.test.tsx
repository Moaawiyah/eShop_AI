import { readFileSync } from "node:fs";
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ProductCard } from "@/components/catalog/product-card";
import { HeroSection } from "@/components/home/hero-section";
import { product } from "@/lib/catalog/test-fixtures";

const css = readFileSync("src/components/motion/depth.css", "utf8");
const [still, moving] = css.split(
  "@media (prefers-reduced-motion: no-preference)",
);

describe("depth styles", () => {
  it("has a rule for every depth class that is rendered, and no unused rule", () => {
    const { container } = render(
      <>
        <HeroSection />
        <ProductCard product={product()} />
      </>,
    );
    const rendered = new Set(
      [...container.querySelectorAll("[class*='depth-']")]
        .flatMap((element) => [...element.classList])
        .filter((name) => name.startsWith("depth-")),
    );
    const styled = new Set(
      [...css.matchAll(/\.(depth-[a-z]+)/g)].map((match) => match[1]),
    );
    expect([...rendered].sort()).toEqual([...styled].sort());
  });

  it("moves nothing for people who prefer reduced motion", () => {
    expect(still).not.toMatch(/transform|translate:|animation:|transition:/);
    expect(moving).toMatch(/animation: depth-float/);
  });

  it("stops the floating objects while the scene is paused", () => {
    expect(moving).toMatch(
      /\[data-paused="true"\] \.depth-float \{\s*animation-play-state: paused;/,
    );
  });
});
