import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { detail } from "@/lib/catalog/test-fixtures";
import { resetStore } from "@/lib/compare/store";
import { STORAGE_KEY } from "@/lib/compare/storage";
import type { CompareItem } from "@/lib/compare/rules";

import { CompareProvider } from "./compare-provider";
import { CompareTable } from "./compare-table";
import { CompareToggle } from "./compare-toggle";
import { CompareTray } from "./compare-tray";

const item = (slug: string, top = "laptops-computers"): CompareItem => ({
  slug,
  name: `Product ${slug}`,
  topSlug: top,
  topName: top === "laptops-computers" ? "Laptops & Computers" : "Audio",
});

function Harness({ items }: { items: CompareItem[] }) {
  return (
    <CompareProvider>
      {items.map((i) => (
        <CompareToggle key={i.slug} item={i} />
      ))}
      <CompareTray />
    </CompareProvider>
  );
}

beforeEach(() => {
  window.sessionStorage.clear();
  resetStore();
});

describe("comparison selection (AC-009)", () => {
  it("accepts four products and rejects the fifth with an announced message", async () => {
    const user = userEvent.setup();
    render(<Harness items={["a", "b", "c", "d", "e"].map((s) => item(s))} />);
    for (const slug of ["a", "b", "c", "d"]) {
      await user.click(
        screen.getByRole("button", { name: `Add to compare: Product ${slug}` }),
      );
    }
    const tray = screen.getByRole("region", { name: "Product comparison" });
    expect(within(tray).getByText("Compare (4 of 4)")).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: "Add to compare: Product e" }),
    );
    const live = screen.getByRole("status");
    expect(live).toHaveAttribute("aria-live", "polite");
    expect(live).toHaveTextContent("up to 4 products");
    expect(within(tray).getByText("Compare (4 of 4)")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Add to compare: Product e" }),
    ).toHaveAttribute("aria-pressed", "false");
  });

  it("rejects a product from another top-level category", async () => {
    const user = userEvent.setup();
    render(<Harness items={[item("a"), item("x", "audio")]} />);
    await user.click(
      screen.getByRole("button", { name: "Add to compare: Product a" }),
    );
    await user.click(
      screen.getByRole("button", { name: "Add to compare: Product x" }),
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "same top-level category",
    );
    expect(screen.getByRole("status")).toHaveTextContent("Laptops & Computers");
  });

  it("toggles off, removes from the tray and clears", async () => {
    const user = userEvent.setup();
    render(<Harness items={[item("a"), item("b")]} />);
    const a = screen.getByRole("button", { name: "Add to compare: Product a" });
    await user.click(a);
    expect(a).toHaveAttribute("aria-pressed", "true");
    await user.click(
      screen.getByRole("button", { name: "Add to compare: Product b" }),
    );
    await user.click(
      screen.getByRole("button", { name: "Remove Product a from comparison" }),
    );
    expect(a).toHaveAttribute("aria-pressed", "false");
    await user.click(screen.getByRole("button", { name: "Clear" }));
    expect(
      screen.queryByRole("region", { name: "Product comparison" }),
    ).toBeNull();
  });

  it("links the tray to a shareable comparison URL", async () => {
    const user = userEvent.setup();
    render(<Harness items={[item("a"), item("b")]} />);
    await user.click(
      screen.getByRole("button", { name: "Add to compare: Product a" }),
    );
    await user.click(
      screen.getByRole("button", { name: "Add to compare: Product b" }),
    );
    expect(screen.getByRole("link", { name: "Compare now" })).toHaveAttribute(
      "href",
      "/compare?products=a,b",
    );
  });

  it("persists for the session in sessionStorage", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<Harness items={[item("a")]} />);
    await user.click(
      screen.getByRole("button", { name: "Add to compare: Product a" }),
    );
    expect(
      JSON.parse(window.sessionStorage.getItem(STORAGE_KEY) ?? "[]"),
    ).toHaveLength(1);
    unmount();
    resetStore();
    render(<Harness items={[item("a")]} />);
    expect(
      await screen.findByRole("region", { name: "Product comparison" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Add to compare: Product a" }),
    ).toHaveAttribute("aria-pressed", "true");
  });

  it("ignores tampered session data", () => {
    window.sessionStorage.setItem(STORAGE_KEY, '[{"slug":1},"x"]');
    render(<Harness items={[item("a")]} />);
    expect(
      screen.queryByRole("region", { name: "Product comparison" }),
    ).toBeNull();
  });
});

describe("CompareToggle accessible name (WCAG 2.5.3)", () => {
  it("contains the visible text, uses no aria-label and keeps the name when pressed", async () => {
    const user = userEvent.setup();
    render(<Harness items={[item("a")]} />);
    const button = screen.getByRole("button", {
      name: "Add to compare: Product a",
    });
    expect(button).not.toHaveAttribute("aria-label");
    expect(button.textContent?.startsWith("Add to compare")).toBe(true);
    await user.click(button);
    expect(button).toHaveAttribute("aria-pressed", "true");
    expect(button).toHaveAccessibleName("Add to compare: Product a");
  });
});

describe("CompareTable", () => {
  const a = detail();
  const b = detail({
    slug: "b",
    name: "Second laptop",
    specifications: [
      {
        key: "cpu",
        name: "Processor",
        value: "Vexel V9",
        unit: null,
        display: "Vexel V9",
      },
      {
        key: "ram_gb",
        name: "Memory",
        value: 32,
        unit: "GB",
        display: "32 GB",
      },
      {
        key: "weight_kg",
        name: "Weight",
        value: 2.3,
        unit: "kg",
        display: "2.3 kg",
      },
    ],
  });

  it("aligns specifications by attribute with a dash for missing values", () => {
    render(<CompareTable products={[a, b]} />);
    const table = screen.getByRole("table");
    const memory = within(table).getByRole("row", { name: /Memory/ });
    expect(
      within(memory)
        .getAllByRole("cell")
        .map((c) => c.textContent),
    ).toEqual(["16 GB", "32 GB"]);
    const weight = within(table).getByRole("row", { name: /Weight/ });
    expect(within(weight).getAllByRole("cell")[0]).toHaveTextContent("—");
    expect(within(weight).getAllByRole("cell")[0]).toHaveTextContent(
      "Not specified",
    );
  });

  it("highlights differing rows only when asked, and says so in text", async () => {
    const user = userEvent.setup();
    render(<CompareTable products={[a, b]} />);
    expect(screen.queryByText("Differs")).toBeNull();
    await user.click(
      screen.getByRole("checkbox", { name: "Highlight differences" }),
    );
    const memory = screen.getByRole("row", { name: /Memory/ });
    const processor = screen.getByRole("row", { name: /Processor/ });
    expect(within(memory).getByText("Differs")).toBeInTheDocument();
    expect(within(processor).queryByText("Differs")).toBeNull();
    await user.click(
      screen.getByRole("checkbox", { name: "Highlight differences" }),
    );
    expect(screen.queryByText("Differs")).toBeNull();
  });

  it("scrolls inside its own positioned container so the page never overflows", () => {
    render(<CompareTable products={[a, b]} />);
    const region = screen.getByRole("region", { name: "Comparison table" });
    // `relative` contains the absolute sr-only text (regression: 360 px overflow).
    expect(region).toHaveClass("relative", "overflow-x-auto");
    expect(region).toHaveAttribute("tabindex", "0");
  });

  it("offers a scrollable, keyboard-focusable region and removal links", () => {
    render(<CompareTable products={[a, b]} />);
    expect(
      screen.getByRole("region", { name: "Comparison table" }),
    ).toHaveAttribute("tabindex", "0");
    expect(
      screen.getByRole("link", { name: `Remove ${a.name} from comparison` }),
    ).toHaveAttribute("href", "/compare?products=b");
  });
});
