import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RatingSummary } from "./rating-summary";

describe("RatingSummary", () => {
  it.each([
    [1, "from 1 review"],
    [2, "from 2 reviews"],
    [3, "from 3 reviews"],
  ])("agrees the noun with a count of %i", (count, text) => {
    render(<RatingSummary rating={{ average: 5, count }} />);
    expect(screen.getByText(new RegExp(`${text}$`))).toBeInTheDocument();
  });

  it("says there are no reviews for a count of 0", () => {
    render(<RatingSummary rating={{ average: null, count: 0 }} />);
    expect(screen.getByText("No reviews yet")).toBeInTheDocument();
  });
});
