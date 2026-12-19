import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ListingRateLimited } from "./listing-rate-limited";

describe("ListingRateLimited", () => {
  it("announces the wait and links back to the same search", () => {
    render(
      <ListingRateLimited
        retryAfterSeconds={42}
        retryHref="/search?q=laptop"
      />,
    );
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Too many searches");
    expect(alert).toHaveTextContent("Please try again in 42 seconds.");
    expect(screen.getByRole("link", { name: "Try again" })).toHaveAttribute(
      "href",
      "/search?q=laptop",
    );
  });

  it("has a message without a wait", () => {
    render(<ListingRateLimited retryAfterSeconds={null} retryHref="/search" />);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Please try again in a moment.",
    );
  });
});
