import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CategoryArt } from "./category-art";

describe("CategoryArt", () => {
  it("draws a known department and nothing for an unknown one", () => {
    const { container, rerender } = render(<CategoryArt slug="audio" />);
    expect(container.querySelector("img")).not.toBeNull();
    rerender(<CategoryArt slug="garden" />);
    expect(container.querySelector("img")).toBeNull();
  });
});
