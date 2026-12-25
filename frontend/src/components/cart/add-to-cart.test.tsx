import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import { cart, cartLine } from "@/lib/commerce/test-fixtures";

import { AddToCart } from "./add-to-cart";
import { CartLinkView } from "./cart-link";

const router = { refresh: vi.fn() };
const api = vi.hoisted(() => ({ get: vi.fn(), setQuantity: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/commerce/api", () => ({ cartApi: api }));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("AddToCart", () => {
  it("adds onto the current quantity and gives feedback", async () => {
    const user = userEvent.setup();
    api.get.mockResolvedValue(cart());
    api.setQuantity.mockResolvedValue(cart());
    render(<AddToCart productId={7} name="Vexel" availability="in_stock" />);
    await user.selectOptions(screen.getByLabelText("Quantity"), "3");
    await user.click(screen.getByRole("button", { name: "Add to cart" }));
    expect(api.setQuantity).toHaveBeenCalledWith(7, 5); // 2 in the cart + 3
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Added 3 × Vexel to your cart.",
    );
    expect(screen.getByRole("link", { name: "View cart" })).toHaveAttribute(
      "href",
      "/cart",
    );
    expect(router.refresh).toHaveBeenCalled();
  });

  it("bounds the quantity to 1 to 10", () => {
    render(<AddToCart productId={7} name="Vexel" availability="low_stock" />);
    const options = screen.getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual([
      "1",
      "2",
      "3",
      "4",
      "5",
      "6",
      "7",
      "8",
      "9",
      "10",
    ]);
  });

  it("is unavailable for out-of-stock products", () => {
    render(
      <AddToCart productId={7} name="Vexel" availability="out_of_stock" />,
    );
    expect(screen.queryByRole("button", { name: "Add to cart" })).toBeNull();
    expect(screen.getByText(/currently unavailable/)).toBeInTheDocument();
  });

  it("says nothing was saved and refreshes on cart_changed", async () => {
    const user = userEvent.setup();
    api.get.mockResolvedValue(cart());
    api.setQuantity.mockRejectedValue(
      new ApiError({
        status: 409,
        code: "cart_changed",
        title: "t",
        detail: "d",
      }),
    );
    render(<AddToCart productId={7} name="Vexel" availability="in_stock" />);
    await user.click(screen.getByRole("button", { name: "Add to cart" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "that change was not saved",
    );
    expect(router.refresh).toHaveBeenCalled();
    expect(screen.queryByRole("link", { name: "View cart" })).toBeNull();
  });

  it("tells staff that shopping needs a customer account", async () => {
    const user = userEvent.setup();
    api.get.mockRejectedValue(
      new ApiError({
        status: 403,
        code: "back_office_account",
        title: "t",
        detail: "d",
      }),
    );
    render(<AddToCart productId={7} name="Vexel" availability="in_stock" />);
    await user.click(screen.getByRole("button", { name: "Add to cart" }));
    expect(
      await screen.findByText(
        "This is a staff account. To shop, sign out and use a customer account.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Something went wrong/)).toBeNull();
    expect(api.setQuantity).not.toHaveBeenCalled();
  });

  it("shows a safe message when stock is insufficient", async () => {
    const user = userEvent.setup();
    api.get.mockResolvedValue(cart({ lines: [cartLine({ quantity: 1 })] }));
    api.setQuantity.mockRejectedValue(
      new ApiError({
        status: 409,
        code: "insufficient_stock",
        title: "t",
        detail: "d",
      }),
    );
    render(<AddToCart productId={7} name="Vexel" availability="in_stock" />);
    await user.click(screen.getByRole("button", { name: "Add to cart" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "not available right now",
    );
    expect(screen.queryByRole("link", { name: "View cart" })).toBeNull();
  });
});

describe("CartLinkView", () => {
  it("names the count and hides it when the cart is empty or unknown", () => {
    const { rerender } = render(<CartLinkView count={3} />);
    expect(screen.getByRole("link", { name: "Cart, 3 items" })).toHaveAttribute(
      "href",
      "/cart",
    );
    rerender(<CartLinkView count={1} />);
    expect(screen.getByRole("link", { name: "Cart, 1 item" })).toBeVisible();
    rerender(<CartLinkView count={null} />);
    expect(screen.getByRole("link", { name: "Cart" })).toBeVisible();
  });
});
