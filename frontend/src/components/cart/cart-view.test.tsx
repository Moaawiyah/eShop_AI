import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import { cart, cartLine } from "@/lib/commerce/test-fixtures";

import { CartView } from "./cart-view";

const router = { refresh: vi.fn(), push: vi.fn() };
const api = vi.hoisted(() => ({
  get: vi.fn(),
  setQuantity: vi.fn(),
  remove: vi.fn(),
  acknowledge: vi.fn(),
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/commerce/api", () => ({ cartApi: api }));

const problem = (status: number, code: string) =>
  new ApiError({ status, code, title: "t", detail: "d" });

beforeEach(() => {
  vi.clearAllMocks();
});

describe("CartView", () => {
  it("shows lines, server totals and the shipping preview", () => {
    render(<CartView initial={cart()} signedIn />);
    expect(
      screen.getByRole("heading", { name: "Shopping cart" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Vexel Strider 15")).toBeInTheDocument();
    expect(screen.getByText("$1,499.99 each")).toBeInTheDocument();
    expect(screen.getAllByText("$2,999.98").length).toBeGreaterThan(0);
    expect(screen.getByText("Standard shipping")).toBeInTheDocument();
    expect(screen.getByText("Free")).toBeInTheDocument();
    expect(screen.getByText("$15.00")).toBeInTheDocument();
    expect(screen.getByLabelText("Quantity of Vexel Strider 15")).toHaveValue(
      "2",
    );
    expect(
      screen.getByRole("link", { name: "Proceed to checkout" }),
    ).toHaveAttribute("href", "/checkout");
  });

  it("sends guests to sign in with next=/checkout", () => {
    render(<CartView initial={cart()} signedIn={false} />);
    expect(
      screen.getByRole("link", { name: "Sign in to check out" }),
    ).toHaveAttribute("href", "/sign-in?next=/checkout");
  });

  it("renders the empty state", () => {
    render(
      <CartView
        initial={cart({ lines: [], item_count: 0, shipping_options: [] })}
        signedIn
      />,
    );
    expect(screen.getByText("Your cart is empty")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Continue shopping" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Order summary")).toBeNull();
  });

  it("shows a price change as previous to current and acknowledges it", async () => {
    const user = userEvent.setup();
    const changed = cart({
      lines: [
        cartLine({
          notices: [
            {
              code: "price_changed",
              message: "x",
              previous_price_cents: 159_999,
              current_price_cents: 149_999,
            },
          ],
        }),
      ],
    });
    api.acknowledge.mockResolvedValue(cart());
    render(<CartView initial={changed} signedIn />);
    expect(
      screen.getByText("Price changed from $1,599.99 to $1,499.99."),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Accept updated prices" }),
    );
    expect(api.acknowledge).toHaveBeenCalledTimes(1);
    await waitFor(() =>
      expect(screen.queryByText(/Price changed from/)).toBeNull(),
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Updated prices accepted.",
    );
    expect(router.refresh).toHaveBeenCalled();
  });

  it("shows availability notices as text", () => {
    render(
      <CartView
        initial={cart({
          lines: [
            cartLine({
              notices: [
                { code: "unavailable", message: "gone" },
                { code: "availability_changed", message: "changed" },
              ],
            }),
          ],
        })}
        signedIn
      />,
    );
    expect(screen.getByText(/no longer available/)).toBeInTheDocument();
    expect(screen.getByText(/availability of this item changed/)).toBeVisible();
  });

  it("changes the quantity and announces the update", async () => {
    const user = userEvent.setup();
    api.setQuantity.mockResolvedValue(
      cart({
        lines: [cartLine({ quantity: 3, line_total_cents: 449_997 })],
        item_count: 3,
        subtotal_cents: 449_997,
      }),
    );
    render(<CartView initial={cart()} signedIn />);
    await user.selectOptions(
      screen.getByLabelText("Quantity of Vexel Strider 15"),
      "3",
    );
    expect(api.setQuantity).toHaveBeenCalledWith(7, 3);
    expect(await screen.findAllByText("$4,499.97")).not.toHaveLength(0);
    expect(screen.getByRole("status")).toHaveTextContent(
      "Quantity of Vexel Strider 15 is now 3.",
    );
  });

  it("explains a 409 insufficient_stock without any stock count", async () => {
    const user = userEvent.setup();
    api.setQuantity.mockRejectedValue(problem(409, "insufficient_stock"));
    render(<CartView initial={cart()} signedIn />);
    await user.selectOptions(
      screen.getByLabelText("Quantity of Vexel Strider 15"),
      "9",
    );
    const alert = await screen.findByText(/not available right now/);
    expect(alert.textContent).not.toMatch(/\d/);
    expect(screen.getByLabelText("Quantity of Vexel Strider 15")).toHaveValue(
      "2",
    );
  });

  it("removes a line, moves focus to the heading and shows the empty cart", async () => {
    const user = userEvent.setup();
    api.remove.mockResolvedValue(
      cart({
        lines: [],
        item_count: 0,
        subtotal_cents: 0,
        shipping_options: [],
      }),
    );
    render(<CartView initial={cart()} signedIn />);
    await user.click(
      screen.getByRole("button", { name: /Remove Vexel Strider 15 from cart/ }),
    );
    expect(api.remove).toHaveBeenCalledWith(7);
    expect(await screen.findByText("Your cart is empty")).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Shopping cart" }),
      ).toHaveFocus(),
    );
  });

  it("shows a generic error for an unexpected failure", async () => {
    const user = userEvent.setup();
    api.remove.mockRejectedValue(problem(500, "boom"));
    render(<CartView initial={cart()} signedIn />);
    await user.click(
      screen.getByRole("button", { name: /Remove Vexel Strider 15 from cart/ }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "temporarily unavailable",
    );
    expect(screen.getByText("Vexel Strider 15")).toBeInTheDocument();
  });
});

describe("a change the server did not save (cart_changed)", () => {
  it("says so and shows the current cart", async () => {
    const user = userEvent.setup();
    api.remove.mockRejectedValue(problem(409, "cart_changed"));
    api.get.mockResolvedValue(
      cart({ lines: [], item_count: 0, shipping_options: [] }),
    );
    render(<CartView initial={cart()} signedIn={false} />);
    await user.click(screen.getByRole("button", { name: /Remove/ }));
    expect(await screen.findByText("Your cart is empty")).toBeVisible();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "that change was not saved",
    );
    expect(api.get).toHaveBeenCalledTimes(1);
    expect(router.refresh).toHaveBeenCalled();
  });
});
