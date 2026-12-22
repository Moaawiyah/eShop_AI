"use client";

import { ImageIcon } from "lucide-react";
import Image from "next/image";

import type { Image as ApiImage } from "@/lib/api/models";
import { cn } from "@/lib/utils";

import { useIsRealworld } from "./profile-context";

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
  /** Small slot (thumbnail, cart line): the placeholder shows the icon only. */
  compact?: boolean;
};

/** Stored photographs of verified products are served by the API and shown uncropped. */
const MEDIA_PREFIX = "/api/v1/media/";

/** Fills its positioned parent; shows a neutral placeholder without an image. */
export function ProductImage({
  image,
  sizes,
  priority,
  className,
  compact,
}: ProductImageProps) {
  const realworld = useIsRealworld();
  const src = image ? safeImageSrc(image.url) : null;
  if (!image || !src) {
    if (realworld) {
      return (
        <div
          {...(compact
            ? { role: "img", "aria-label": "No verified photo available" }
            : {})}
          className="absolute inset-0 flex flex-col items-center justify-center gap-1 bg-muted p-2 text-center text-muted-foreground"
        >
          <ImageIcon
            className={compact ? "size-6" : "size-8"}
            aria-hidden="true"
          />
          {compact ? null : <span className="text-xs">No verified photo</span>}
        </div>
      );
    }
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
  const photograph = src.startsWith(MEDIA_PREFIX);
  const picture = (
    <Image
      src={src}
      alt={image.alt_text}
      fill
      sizes={sizes}
      priority={priority}
      // Demo images are small static SVGs and stored photographs are already resized; the
      // optimizer does not process SVG and must not re-fetch the API's media.
      unoptimized
      className={cn(
        "object-cover",
        photograph && "object-contain p-2",
        className,
      )}
    />
  );
  // A photograph is shown whole on a neutral background, so the product is never cropped.
  return photograph ? (
    <div className="absolute inset-0 bg-white">{picture}</div>
  ) : (
    picture
  );
}
