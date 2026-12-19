import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { NavListView } from "./nav-list";
import { SiteFooter } from "./site-footer";
import { SiteHeader } from "./site-header";
import { SiteShell } from "./site-shell";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("next-themes", () => ({
  useTheme: () => ({ theme: "system", setTheme: vi.fn() }),
}));

describe("SiteShell landmarks", () => {
  it("renders header, labelled nav, main and footer", () => {
    render(
      <SiteShell>
        <h1>Page</h1>
      </SiteShell>,
    );

    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(
      screen.getByRole("navigation", { name: "Primary" }),
    ).toBeInTheDocument();
    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("id", "main-content");
    expect(within(main).getByRole("heading", { name: "Page" })).toBeVisible();
    expect(screen.getByRole("contentinfo")).toBeInTheDocument();
  });

  it("hides the AI assistant in the header while the flag is off and links it when on", () => {
    const { rerender } = render(<SiteShell>content</SiteShell>);
    const primary = () => screen.getByRole("navigation", { name: "Primary" });
    expect(
      within(primary()).queryByRole("link", { name: "AI assistant" }),
    ).not.toBeInTheDocument();

    rerender(
      <SiteShell header={<SiteHeader assistantEnabled />}>content</SiteShell>,
    );
    expect(
      within(primary()).getByRole("link", { name: "AI assistant" }),
    ).toHaveAttribute("href", "/assistant");
  });

  it("states that payments are simulated in the footer", () => {
    render(<SiteShell>content</SiteShell>);
    expect(
      within(screen.getByRole("contentinfo")).getByText(
        "Portfolio demo — all payments are simulated; no real orders are placed.",
      ),
    ).toBeInTheDocument();
  });

  it("makes the skip link the first tab stop and targets main", async () => {
    const user = userEvent.setup();
    render(<SiteShell>content</SiteShell>);
    await user.tab();

    const skip = screen.getByRole("link", { name: "Skip to main content" });
    expect(skip).toHaveFocus();
    expect(skip).toHaveAttribute("href", "#main-content");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
  });
});

describe("SiteFooter", () => {
  it("links the system status page, which is not in the shop's main menu", () => {
    render(<SiteFooter />);
    const footer = screen.getByRole("navigation", { name: "Footer" });
    expect(
      within(footer).getByRole("link", { name: "System status" }),
    ).toHaveAttribute("href", "/status");
    expect(screen.getByText(/all payments are simulated/)).toBeVisible();
  });
});

describe("NavList", () => {
  it("marks the current page and hides the assistant while its flag is off", () => {
    render(<NavListView orientation="horizontal" pathname="/" />);

    const links = screen.getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["Home"]);
    expect(links[0]).toHaveAttribute("aria-current", "page");
    expect(screen.queryByText("AI assistant")).not.toBeInTheDocument();
  });

  it("shows the AI assistant link when the flag is on", () => {
    render(
      <NavListView
        orientation="horizontal"
        pathname="/assistant"
        assistantEnabled
      />,
    );
    const link = screen.getByRole("link", { name: "AI assistant" });
    expect(link).toHaveAttribute("href", "/assistant");
    expect(link).toHaveAttribute("aria-current", "page");
  });

  it("does not mark Home as current on other paths", () => {
    render(<NavListView orientation="vertical" pathname="/elsewhere" />);
    expect(screen.getByRole("link", { name: "Home" })).not.toHaveAttribute(
      "aria-current",
    );
  });
});
