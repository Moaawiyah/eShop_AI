import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { HeroScene } from "./hero-scene";

describe("HeroScene", () => {
  it("can be paused and started again (WCAG 2.2.2)", () => {
    const { container } = render(<HeroScene />);
    const scene = container.firstElementChild;
    expect(scene).toHaveAttribute("data-paused", "false");

    fireEvent.click(screen.getByRole("button", { name: "Pause animation" }));
    expect(scene).toHaveAttribute("data-paused", "true");

    fireEvent.click(screen.getByRole("button", { name: "Play animation" }));
    expect(scene).toHaveAttribute("data-paused", "false");
  });

  it("keeps the drawings out of the accessibility tree", () => {
    render(<HeroScene />);
    expect(screen.queryByRole("img")).toBeNull();
  });
});
