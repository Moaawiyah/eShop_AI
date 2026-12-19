import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { product } from "@/lib/catalog/test-fixtures";

import HomePage from "./(storefront)/page";

const fetchListing = vi.fn();
const loadAssistantFlag = vi.fn();
vi.mock("@/lib/catalog/server", () => ({
  fetchListing: (state: { sort: string }) => fetchListing(state),
  fetchCategoryTree: async () => ({ items: [] }),
}));
vi.mock("@/lib/assistant/flag", () => ({
  loadAssistantFlag: () => loadAssistantFlag(),
}));

const show = () => act(async () => void render(<HomePage />));

describe("home page", () => {
  beforeEach(() => {
    vi.stubGlobal("matchMedia", () => ({
      matches: true,
      addEventListener: () => {},
      removeEventListener: () => {},
    }));
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        disconnect() {}
      },
    );
    fetchListing.mockReset().mockResolvedValue({ items: [product()] });
    loadAssistantFlag.mockReset().mockResolvedValue(true);
    return () => vi.unstubAllGlobals();
  });

  it("offers the assistant only when it is switched on", async () => {
    await show();
    expect(
      screen.getByRole("link", { name: "Ask the assistant" }),
    ).toHaveAttribute("href", "/assistant");
  });

  it.each([false, null])("hides the assistant for %s", async (flag) => {
    loadAssistantFlag.mockResolvedValue(flag);
    await show();
    expect(screen.queryByText("Ask the assistant")).toBeNull();
    expect(screen.getByRole("link", { name: "See products" })).toHaveAttribute(
      "href",
      "#products",
    );
  });

  it("keeps the other sort orders when one of them fails", async () => {
    fetchListing.mockImplementation(async ({ sort }: { sort: string }) => {
      if (sort === "rating") throw new Error("down");
      return { items: [product()] };
    });
    await show();
    expect(screen.getAllByRole("article")).toHaveLength(1);
    await userEvent.click(screen.getByRole("tab", { name: "Top rated" }));
    expect(
      screen.getByRole("tabpanel", { name: "Top rated" }),
    ).toHaveTextContent("could not be loaded");
  });
});
