import { readFileSync } from "node:fs";
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CategoryBanner } from "@/components/catalog/category-banner";
import { ProductCard } from "@/components/catalog/product-card";
import { HeroSection } from "@/components/home/hero-section";
import { CategoriesSection } from "@/components/home/home-sections";
import { ImageGallery } from "@/components/product/image-gallery";
import { product } from "@/lib/catalog/test-fixtures";

const read = (path: string) => readFileSync(path, "utf8");
const classes = (css: string) =>
  new Set([...css.matchAll(/\.(x[0-9a-z]{5,})/g)].map((match) => match[1]));

describe("storefront theme", () => {
  it("has a style rule for every Astryx class the storefront renders", () => {
    const { container } = render(
      <>
        <HeroSection />
        <CategoriesSection
          categories={[{ slug: "audio", name: "Audio", children: [] }]}
        />
        <CategoryBanner name="Garden" path={[]} />
        <ProductCard product={product()} />
        <ImageGallery images={[]} tint="blue" />
      </>,
    );
    const all = classes(
      read("node_modules/@astryxdesign/core/dist/astryx.css"),
    );
    const built = classes(read("src/themes/eshop/built/astryx-subset.css"));
    const rendered = [...container.querySelectorAll("[class]")]
      .flatMap((element) => [...element.classList])
      .filter((name) => all.has(name));

    expect(rendered.length).toBeGreaterThan(10);
    expect(rendered.filter((name) => !built.has(name))).toEqual([]);
  });
});
