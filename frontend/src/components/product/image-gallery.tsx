"use client";

import { Card } from "@astryxdesign/core/Card";
import { useRef, useState, type KeyboardEvent } from "react";

import { ProductImage } from "@/components/catalog/product-image";
import type { Image } from "@/lib/api/models";
import type { CategoryTint } from "@/lib/catalog/category-tint";
import { cn } from "@/lib/utils";

/**
 * Primary image with thumbnails. Thumbnails are toggle buttons: Tab reaches
 * each, Enter/Space selects, and the arrow keys, Home and End move between
 * them. The alt text comes from the API.
 */
export function ImageGallery({
  images,
  tint = "muted",
}: {
  images: readonly Image[];
  /** Colour of the product's department. */
  tint?: CategoryTint;
}) {
  const [index, setIndex] = useState(0);
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const current = images[index] ?? null;

  function select(next: number) {
    setIndex(next);
    buttons.current[next]?.focus();
  }

  function onKeyDown(event: KeyboardEvent) {
    const last = images.length - 1;
    const target =
      event.key === "ArrowRight" || event.key === "ArrowDown"
        ? (index + 1) % images.length
        : event.key === "ArrowLeft" || event.key === "ArrowUp"
          ? (index - 1 + images.length) % images.length
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? last
              : null;
    if (target === null) return;
    event.preventDefault();
    select(target);
  }

  return (
    <div className="space-y-3">
      <Card
        variant={tint}
        padding={0}
        className="relative aspect-[4/3] overflow-hidden lg:aspect-square"
      >
        <ProductImage
          key={current?.url ?? "none"}
          image={current}
          sizes="(min-width: 1024px) 50vw, 100vw"
          priority
          className="object-contain"
        />
      </Card>
      {images.length > 1 ? (
        <div
          role="group"
          aria-label="Product images"
          onKeyDown={onKeyDown}
          className="flex flex-wrap gap-2"
        >
          {images.map((image, position) => (
            <button
              key={`${image.url}-${position}`}
              ref={(node) => {
                buttons.current[position] = node;
              }}
              type="button"
              aria-pressed={position === index}
              aria-label={`Show image ${position + 1} of ${images.length}: ${image.alt_text}`}
              onClick={() => setIndex(position)}
              className={cn(
                "relative size-16 overflow-hidden rounded-lg border bg-muted outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
                position === index && "border-primary ring-2 ring-primary",
              )}
            >
              <ProductImage image={image} sizes="64px" compact />
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
