import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { CategoryMenu } from "./category-menu";
import { SearchForm } from "./search-form";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

describe("SearchForm", () => {
  it("is a labelled search landmark that submits GET /search?q=", () => {
    render(<SearchForm />);
    const form = screen.getByRole("search");
    expect(form).toHaveAttribute("action", "/search");
    expect(form).toHaveAttribute("method", "get");
    const input = screen.getByLabelText("Search products");
    expect(input).toHaveAttribute("name", "q");
    expect(input).toBeRequired();
    expect(screen.getByRole("button", { name: "Search" })).toHaveAttribute(
      "type",
      "submit",
    );
  });
});

describe("CategoryMenu", () => {
  it("opens a keyboard-operable menu of real category links", async () => {
    const user = userEvent.setup();
    render(
      <CategoryMenu
        categories={[
          { slug: "audio", name: "Audio", children: [] },
          { slug: "tvs-monitors", name: "TVs & Monitors", children: [] },
        ]}
      />,
    );
    await user.tab();
    await user.keyboard("{Enter}");
    const item = await screen.findByRole("menuitem", {
      name: "TVs & Monitors",
    });
    expect(item).toHaveAttribute("href", "/c/tvs-monitors");
    expect(screen.getByRole("menuitem", { name: "Audio" })).toBeInTheDocument();
  });
});
