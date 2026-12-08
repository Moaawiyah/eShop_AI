import { ImageIcon } from "lucide-react";
import Image from "next/image";

import type { Image as ApiImage } from "@/lib/api/models";
import { cn } from "@/lib/utils";

/** Only same-origin paths are rendered; anything else is treated as missing. */
export function safeImageSrc(url: string): string | null {
  return url.startsWith("/") && !url.startsWith("//") && !url.includes("\\")
    ? url
    : null;
}

type ProductImageProps = {
  image: Pick<ApiImage, "url" | "alt_text"> | null;
  sizes: string;
  priority?: boolean;
  className?: string;
};

/** Fills its positioned parent; shows a neutral placeholder without an image. */
export function ProductImage({
  image,
  sizes,
  priority,
  className,
}: ProductImageProps) {
  const src = image ? safeImageSrc(image.url) : null;
  if (!image || !src) {
    return (
      <div
        role="img"
        aria-label="No image available"
        className="absolute inset-0 flex items-center justify-center bg-muted text-muted-foreground"
      >
        <ImageIcon className="size-8" aria-hidden="true" />
      </div>
    );
  }
  return (
    <Image
      src={src}
      alt={image.alt_text}
      fill
      sizes={sizes}
      priority={priority}
      // Demo images are small static SVGs; the optimizer does not process SVG.
      unoptimized
      className={cn("object-cover", className)}
    />
  );
}
