import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PointerTilt } from "./pointer-tilt";

function setup() {
  render(<PointerTilt as="article">Card</PointerTilt>);
  const card = screen.getByRole("article");
  card.getBoundingClientRect = () => new DOMRect(100, 50, 200, 100);
  const tilt = () => [
    card.style.getPropertyValue("--tilt-x"),
    card.style.getPropertyValue("--tilt-y"),
  ];
  return { card, tilt };
}

describe("PointerTilt", () => {
  it("reports where a mouse is, from -1 to 1, and clears it on leave", () => {
    const { card, tilt } = setup();

    fireEvent.pointerMove(card, {
      pointerType: "mouse",
      clientX: 250,
      clientY: 50,
    });
    expect(tilt()).toEqual(["0.500", "-1.000"]);

    fireEvent.pointerLeave(card);
    expect(tilt()).toEqual(["", ""]);
  });

  it("stays within range when the pointer is past the edge", () => {
    const { card, tilt } = setup();
    fireEvent.pointerMove(card, {
      pointerType: "mouse",
      clientX: 900,
      clientY: -900,
    });
    expect(tilt()).toEqual(["1.000", "-1.000"]);
  });

  it("ignores touch, which is usually a scroll", () => {
    const { card, tilt } = setup();
    fireEvent.pointerMove(card, {
      pointerType: "touch",
      clientX: 250,
      clientY: 60,
    });
    expect(tilt()).toEqual(["", ""]);
  });
});
