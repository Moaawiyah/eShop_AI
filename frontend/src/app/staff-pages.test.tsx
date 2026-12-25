import { render, screen } from "@testing-library/react";
import { Suspense, isValidElement, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";

import AccountPage from "./(account)/account/page";
import AddressesPage from "./(account)/account/addresses/page";
import OrderPage from "./(account)/account/orders/[orderNumber]/page";
import OrdersPage from "./(account)/account/orders/page";
import WishlistPage from "./(account)/account/wishlist/page";
import CartPage from "./(storefront)/cart/page";
import ConfirmationPage from "./(storefront)/checkout/confirmation/[orderNumber]/page";
import CheckoutPage from "./(storefront)/checkout/page";

const mocks = vi.hoisted(() => ({ read: vi.fn(), getSession: vi.fn() }));
vi.mock("@/lib/auth/session", () => ({ getSession: mocks.getSession }));
vi.mock("@/lib/commerce/server", () => ({
  fetchCart: mocks.read,
  fetchWishlist: mocks.read,
  fetchAddresses: mocks.read,
  fetchOrders: mocks.read,
  fetchOrder: mocks.read,
}));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
  redirect: () => {
    throw new Error("NEXT_REDIRECT");
  },
}));
vi.mock("@/components/account/profile-form", () => ({
  ProfileForm: () => <p>profile form</p>,
}));
vi.mock("@/components/auth/change-password-form", () => ({
  ChangePasswordForm: () => <p>password form</p>,
}));
vi.mock("@/components/auth/session-manager", () => ({
  SessionManager: () => <p>session list</p>,
}));

const user = { email: "root@example.test", display_name: "Root" };
const staff = { authenticated: true, user, roles: ["administrator"] };
const problem = (status: number, code: string) =>
  new ApiError({ status, code, title: "t", detail: "d" });

const params = Promise.resolve({ orderNumber: "ES-1" });
const searchParams = Promise.resolve({});

/** Awaits the async server component inside the page's Suspense boundary. */
async function content(node: ReactNode): Promise<ReactNode> {
  if (!isValidElement<{ children?: ReactNode }>(node)) return null;
  if (node.type === Suspense) {
    const child = node.props.children;
    if (!isValidElement(child)) return null;
    const load = child.type as (props: unknown) => Promise<ReactNode>;
    return load(child.props);
  }
  for (const item of [node.props.children].flat()) {
    const found = await content(item);
    if (found) return found;
  }
  return null;
}

const PAGES = [
  { name: "cart", page: () => CartPage(), heading: 1 },
  { name: "checkout", page: () => CheckoutPage(), heading: 1 },
  {
    name: "confirmation",
    page: () => ConfirmationPage({ params }),
    heading: 1,
  },
  { name: "order list", page: () => OrdersPage({ searchParams }), heading: 2 },
  { name: "order", page: () => OrderPage({ params }), heading: 1 },
  { name: "addresses", page: () => AddressesPage(), heading: 2 },
  { name: "wishlist", page: () => WishlistPage(), heading: 1 },
];

beforeEach(() => {
  mocks.read.mockReset();
  mocks.getSession.mockReset().mockResolvedValue(staff);
});

describe.each(PAGES)("$name page with a staff account", (entry) => {
  it("explains the refusal and leads to the admin area", async () => {
    mocks.read.mockRejectedValue(problem(403, "back_office_account"));
    render(await content(entry.page()));
    expect(
      screen.getByRole("heading", {
        level: entry.heading,
        name: "This is a staff account",
      }),
    ).toBeVisible();
    expect(screen.getByText(/need a customer account/)).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Go to the admin area" }),
    ).toHaveAttribute("href", "/admin");
  });

  it.each([
    [403, "permission_denied"],
    [403, "csrf_failed"],
    [500, "internal_error"],
  ])("does not hide a %i %s", async (status, code) => {
    mocks.read.mockRejectedValue(problem(status, code));
    await expect(content(entry.page())).rejects.toMatchObject({ code });
  });
});

describe("account page", () => {
  it("offers staff no shopper cards or profile form", async () => {
    render(await content(AccountPage()));
    expect(screen.getByText("This is a staff account")).toBeVisible();
    for (const name of [/Orders/, /Addresses/, /Wishlist/]) {
      expect(screen.queryByRole("link", { name })).not.toBeInTheDocument();
    }
    expect(screen.queryByText("profile form")).not.toBeInTheDocument();
    expect(screen.getByText("password form")).toBeVisible();
    expect(screen.getByText("session list")).toBeVisible();
  });

  it("keeps the cards and profile for a customer", async () => {
    mocks.getSession.mockResolvedValue({ authenticated: true, user });
    render(await content(AccountPage()));
    expect(screen.getByRole("link", { name: /Orders/ })).toBeVisible();
    expect(screen.getByText("profile form")).toBeVisible();
    expect(
      screen.queryByText("This is a staff account"),
    ).not.toBeInTheDocument();
  });
});
