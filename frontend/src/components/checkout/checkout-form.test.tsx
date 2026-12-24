import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import { address, cart, cartLine, order } from "@/lib/commerce/test-fixtures";

import { CheckoutForm } from "./checkout-form";

const router = { refresh: vi.fn(), push: vi.fn(), replace: vi.fn() };
const orders = vi.hoisted(() => ({ place: vi.fn() }));
const carts = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/commerce/api", () => ({
  ordersApi: orders,
  cartApi: carts,
}));

const NOTICE =
  "Payments are simulated. No real payment is taken and no card details are collected.";

const problem = (status: number, code: string, extra = {}) =>
  new ApiError({ status, code, title: "t", detail: "d", ...extra });

function renderCheckout(addresses = [address()]) {
  const user = userEvent.setup();
  render(<CheckoutForm initialCart={cart()} addresses={addresses} />);
  return user;
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("simulated payment (FR-PAY, AC-013)", () => {
  it("shows the persistent notice and the three simulated outcomes", () => {
    renderCheckout();
    expect(screen.getByRole("note")).toHaveTextContent(NOTICE);
    const group = screen.getByRole("group", {
      name: "Choose the simulated payment result",
    });
    expect(
      within(group)
        .getAllByRole("radio")
        .map((r) => r.getAttribute("value")),
    ).toEqual(["approved", "declined", "processing_error"]);
    expect(screen.getByRole("radio", { name: /Approved/ })).toBeChecked();
  });

  it("renders no card, CVV or bank inputs", () => {
    renderCheckout([]); // the new-address fields are shown too
    const inputs = document.querySelectorAll("input, select, textarea");
    for (const input of inputs) {
      expect(input.getAttribute("autocomplete") ?? "").not.toMatch(/^cc-/);
    }
    expect(
      screen.queryByLabelText(
        /card number|cvv|cvc|expiry|iban|account number/i,
      ),
    ).toBeNull();
    expect(document.body.textContent).not.toMatch(/card number|cvv|cvc|iban/i);
  });
});

describe("validation", () => {
  it("flags the new-address fields and sends nothing", async () => {
    const user = renderCheckout([]);
    await user.click(screen.getByRole("button", { name: "Place order" }));
    expect(orders.place).not.toHaveBeenCalled();
    const name = screen.getByLabelText("Full name");
    expect(name).toHaveAttribute("aria-invalid", "true");
    expect(name).toHaveFocus();
    expect(screen.getByText("Enter the street address.")).toBeInTheDocument();
    expect(screen.getByText("Enter the postal code.")).toBeInTheDocument();
  });

  it("rejects an invalid postal code", async () => {
    const user = renderCheckout([]);
    await user.type(screen.getByLabelText("Full name"), "Ada");
    await user.type(screen.getByLabelText("Address line 1"), "1 Way");
    await user.type(screen.getByLabelText("City"), "London");
    await user.type(screen.getByLabelText("Postal code"), "!!");
    await user.click(screen.getByRole("button", { name: "Place order" }));
    expect(screen.getByLabelText("Postal code")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(orders.place).not.toHaveBeenCalled();
  });
});

describe("placing the order", () => {
  it("sends the saved address, server total and an idempotency key", async () => {
    orders.place.mockResolvedValue(order());
    const user = renderCheckout();
    await user.click(screen.getByRole("radio", { name: /Express shipping/ }));
    expect(screen.getAllByText("$3,014.98").length).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: "Place order" }));
    await waitFor(() => expect(orders.place).toHaveBeenCalledTimes(1));
    const [body, key] = orders.place.mock.calls[0] as [object, string];
    expect(body).toEqual({
      shipping_method: "express",
      payment_outcome: "approved",
      expected_total_cents: 301_498,
      address_id: 3,
    });
    expect(key).toMatch(/^[A-Za-z0-9_-]{16,64}$/);
    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith(
        "/checkout/confirmation/ORD-20261201-ABC123",
      ),
    );
  });

  it("sends a typed new address inline", async () => {
    orders.place.mockResolvedValue(order());
    const user = renderCheckout([]);
    await user.type(screen.getByLabelText("Full name"), "Grace Hopper");
    await user.type(screen.getByLabelText("Address line 1"), "2 Navy Rd");
    await user.type(screen.getByLabelText("City"), "Arlington");
    await user.type(screen.getByLabelText("Postal code"), "22202");
    await user.click(screen.getByRole("button", { name: "Place order" }));
    await waitFor(() => expect(orders.place).toHaveBeenCalled());
    expect(orders.place.mock.calls[0]?.[0]).toMatchObject({
      shipping_address: {
        full_name: "Grace Hopper",
        line1: "2 Navy Rd",
        line2: null,
        city: "Arlington",
        postal_code: "22202",
        country_code: "US",
      },
    });
  });

  it("blocks a double submit while the request is pending", async () => {
    let resolve: (value: ReturnType<typeof order>) => void = () => undefined;
    orders.place.mockReturnValue(
      new Promise((r) => {
        resolve = r;
      }),
    );
    const user = renderCheckout();
    const button = screen.getByRole("button", { name: "Place order" });
    await user.click(button);
    await user.click(screen.getByRole("button", { name: "Placing order…" }));
    await user.keyboard("{Enter}");
    expect(orders.place).toHaveBeenCalledTimes(1);
    resolve(order());
    await waitFor(() => expect(router.push).toHaveBeenCalled());
  });

  it("reuses the key when retrying after a network failure", async () => {
    orders.place
      .mockRejectedValueOnce(problem(0, "network_error"))
      .mockResolvedValueOnce(order());
    const user = renderCheckout();
    await user.click(screen.getByRole("button", { name: "Place order" }));
    expect(await screen.findByText(/temporarily unavailable/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Place order" }));
    await waitFor(() => expect(orders.place).toHaveBeenCalledTimes(2));
    expect(orders.place.mock.calls[1]?.[1]).toBe(
      orders.place.mock.calls[0]?.[1],
    );
  });

  it("starts a new attempt (new key) after a definitive answer", async () => {
    orders.place.mockRejectedValueOnce(problem(409, "out_of_stock"));
    orders.place.mockResolvedValueOnce(order());
    const user = renderCheckout();
    await user.click(screen.getByRole("button", { name: "Place order" }));
    expect(await screen.findByText(/no longer available/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Place order" }));
    await waitFor(() => expect(orders.place).toHaveBeenCalledTimes(2));
    expect(orders.place.mock.calls[1]?.[1]).not.toBe(
      orders.place.mock.calls[0]?.[1],
    );
  });

  it("uses a new key when the request changed", async () => {
    orders.place.mockRejectedValue(problem(0, "timeout"));
    const user = renderCheckout();
    await user.click(screen.getByRole("button", { name: "Place order" }));
    await screen.findByText(/temporarily unavailable/);
    await user.click(screen.getByRole("radio", { name: /Express shipping/ }));
    await user.click(screen.getByRole("button", { name: "Place order" }));
    await waitFor(() => expect(orders.place).toHaveBeenCalledTimes(2));
    expect(orders.place.mock.calls[1]?.[1]).not.toBe(
      orders.place.mock.calls[0]?.[1],
    );
  });
});

describe("cart_changed", () => {
  it("refreshes the cart, shows what changed and asks to review", async () => {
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
    orders.place.mockRejectedValue(problem(409, "cart_changed"));
    carts.get.mockResolvedValue(changed);
    const user = renderCheckout();
    await user.click(screen.getByRole("button", { name: "Place order" }));
    expect(await screen.findByText(/Your cart changed/)).toBeVisible();
    expect(carts.get).toHaveBeenCalledTimes(1);
    expect(
      await screen.findByText("Price changed from $1,599.99 to $1,499.99."),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Accept updated prices" }),
    ).toBeVisible();
  });
});

describe("cart_empty (bought or emptied in another tab)", () => {
  const empty = cart({ lines: [], item_count: 0, shipping_options: [] });

  async function placeOnAnEmptiedCart() {
    orders.place.mockRejectedValue(problem(409, "cart_empty"));
    const user = userEvent.setup();
    const view = render(
      <CheckoutForm initialCart={cart()} addresses={[address()]} />,
    );
    await user.click(screen.getByRole("button", { name: "Place order" }));
    return view;
  }

  function expectNothingToOrder() {
    expect(screen.getByRole("alert")).toHaveTextContent(
      "An order may already have been placed",
    );
    expect(
      screen.getByRole("link", { name: "View order history" }),
    ).toHaveAttribute("href", "/account/orders");
    expect(screen.queryByRole("button", { name: "Place order" })).toBeNull();
    expect(screen.queryByText("Vexel Strider 15")).toBeNull();
  }

  it("reloads the cart, removes the form and links order history", async () => {
    carts.get.mockResolvedValue(empty);
    const view = await placeOnAnEmptiedCart();
    await waitFor(() => expect(router.refresh).toHaveBeenCalled());
    expect(carts.get).toHaveBeenCalledTimes(1);
    expectNothingToOrder();
    // the refreshed server cart keeps the explanation
    view.rerender(<CheckoutForm initialCart={empty} addresses={[address()]} />);
    expectNothingToOrder();
    // a later visit with new items shows the form again
    view.rerender(
      <CheckoutForm initialCart={cart()} addresses={[address()]} />,
    );
    expect(screen.getByRole("button", { name: "Place order" })).toBeEnabled();
  });

  it("removes the form even when the cart cannot be reloaded", async () => {
    carts.get.mockRejectedValue(problem(0, "network_error"));
    await placeOnAnEmptiedCart();
    await screen.findByRole("link", { name: "View order history" });
    expectNothingToOrder();
  });

  it("says nothing about an order when the cart was empty on arrival", () => {
    render(<CheckoutForm initialCart={empty} addresses={[address()]} />);
    expect(screen.getByText("Your cart is empty")).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("button", { name: "Place order" })).toBeNull();
  });
});

describe("payment failures", () => {
  it.each([
    ["declined", "The simulated payment was declined."],
    ["processing_error", "The simulated payment hit a processing error."],
  ] as const)(
    "shows the %s result and keeps the cart",
    async (outcome, text) => {
      orders.place.mockResolvedValue(
        order({ status: "payment_failed", payment_outcome: outcome }),
      );
      const user = renderCheckout();
      await user.click(
        screen.getByRole("radio", {
          name: new RegExp(
            outcome === "declined" ? "Declined" : "Processing error",
          ),
        }),
      );
      await user.click(screen.getByRole("button", { name: "Place order" }));
      const alert = (await screen.findByText("Payment not completed")).closest(
        "[role=alert]",
      ) as HTMLElement;
      expect(alert).toHaveTextContent(text);
      expect(alert).toHaveTextContent("your cart is unchanged");
      expect(router.push).not.toHaveBeenCalled();
      expect(screen.getByText("Vexel Strider 15")).toBeInTheDocument();
      expect(screen.getByRole("note")).toHaveTextContent(NOTICE);
    },
  );

  it("try again starts a fresh attempt with a new key", async () => {
    orders.place
      .mockResolvedValueOnce(
        order({ status: "payment_failed", payment_outcome: "declined" }),
      )
      .mockResolvedValueOnce(order());
    const user = renderCheckout();
    await user.click(screen.getByRole("button", { name: "Place order" }));
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    expect(screen.getByRole("button", { name: "Place order" })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Place order" }));
    await waitFor(() => expect(orders.place).toHaveBeenCalledTimes(2));
    expect(orders.place.mock.calls[1]?.[1]).not.toBe(
      orders.place.mock.calls[0]?.[1],
    );
  });

  it("sends the customer to sign in when the session ended", async () => {
    orders.place.mockRejectedValue(problem(401, "unauthenticated"));
    const user = renderCheckout();
    await user.click(screen.getByRole("button", { name: "Place order" }));
    await waitFor(() =>
      expect(router.replace).toHaveBeenCalledWith("/sign-in?next=/checkout"),
    );
  });
});
