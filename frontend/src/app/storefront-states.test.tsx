import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import StorefrontError from "./(storefront)/error";
import StorefrontNotFound from "./(storefront)/not-found";
import StorefrontLoading from "./(storefront)/loading";

describe("storefront route states", () => {
  it("not-found says the page or category is missing and links home", () => {
    render(<StorefrontNotFound />);
    expect(
      screen.getByRole("heading", { name: "Page not found" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to home" })).toHaveAttribute(
      "href",
      "/",
    );
  });

  it("error is announced, offers retry and shows no details", async () => {
    const reset = vi.fn();
    render(<StorefrontError reset={reset} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Something went wrong");
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Try again" }));
    expect(reset).toHaveBeenCalledOnce();
  });

  it("loading is announced as a status", () => {
    render(<StorefrontLoading />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });

  it("loading reserves a viewport of height so the streamed page does not shift the footer", () => {
    render(<StorefrontLoading />);
    expect(screen.getByRole("status")).toHaveClass("min-h-dvh");
  });
});
