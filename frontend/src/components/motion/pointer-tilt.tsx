"use client";

import "./depth.css";

import type { ComponentProps, PointerEvent } from "react";

type PointerTiltProps = ComponentProps<"div"> & { as?: "div" | "article" };

/** Where the pointer is along an edge, from -1 (start) through 0 (middle) to 1 (end). */
function position(pointer: number, start: number, size: number): string {
  if (size === 0) return "0";
  const value = ((pointer - start) / size) * 2 - 1;
  return Math.min(1, Math.max(-1, value)).toFixed(3);
}

function follow(event: PointerEvent<HTMLElement>) {
  // A finger covers what it touches and is usually scrolling.
  if (event.pointerType === "touch") return;
  const { style } = event.currentTarget;
  const box = event.currentTarget.getBoundingClientRect();
  style.setProperty("--tilt-x", position(event.clientX, box.left, box.width));
  style.setProperty("--tilt-y", position(event.clientY, box.top, box.height));
}

function rest(event: PointerEvent<HTMLElement>) {
  event.currentTarget.style.removeProperty("--tilt-x");
  event.currentTarget.style.removeProperty("--tilt-y");
}

/**
 * Tells the styles in `depth.css` where the pointer is. It writes CSS variables instead of
 * state, so moving the pointer renders nothing in React.
 */
export function PointerTilt({ as: Tag = "div", ...props }: PointerTiltProps) {
  return <Tag {...props} onPointerMove={follow} onPointerLeave={rest} />;
}
