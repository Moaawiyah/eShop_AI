import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { WishlistEntry } from "@/lib/api/models";
import { WishlistToggle } from "@/components/wishlist/wishlist-toggle";
import { WishlistView } from "@/components/wishlist/wishlist-view";
import { address, cartLine } from "@/lib/commerce/test-fixtures";

import { AddressManager } from "./address-manager";
import { ProfileForm } from "./profile-form";

const router = { refresh: vi.fn(), replace: vi.fn() };
const api = vi.hoisted(() => ({
  addresses: {
    list: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    remove: vi.fn(),
  },
  profile: { update: vi.fn() },
  wishlist: {
    list: vi.fn(),
    add: vi.fn(),
    remove: vi.fn(),
    moveToCart: vi.fn(),
  },
}));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/commerce/api", () => ({
  addressApi: api.addresses,
  profileApi: api.profile,
  wishlistApi: api.wishlist,
}));

const problem = (status: number, code: string, extra = {}) =>
  new ApiError({ status, code, title: "t", detail: "d", ...extra });

beforeEach(() => {
  vi.clearAllMocks();
});

async function fillAddress(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Full name"), "Grace Hopper");
  await user.type(screen.getByLabelText("Address line 1"), "2 Navy Rd");
  await user.type(screen.getByLabelText("City"), "Arlington");
  await user.type(screen.getByLabelText("Postal code"), "22202");
}

describe("AddressManager", () => {
  it("lists addresses with the default marked", () => {
    render(
      <AddressManager
        initial={[
          address(),
          address({ id: 4, full_name: "Bob", is_default: false }),
        ]}
      />,
    );
    expect(screen.getByText("Saved addresses (2 of 10)")).toBeVisible();
    expect(screen.getByText("Default")).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Set as default Bob" }),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Set as default Ada Lovelace" }),
    ).toBeNull();
  });

  it("shows an empty state", () => {
    render(<AddressManager initial={[]} />);
    expect(screen.getByText("No saved addresses")).toBeVisible();
  });

  it("validates, then adds an address and refreshes the list", async () => {
    const user = userEvent.setup();
    api.addresses.create.mockResolvedValue(address({ id: 9 }));
    api.addresses.list.mockResolvedValue({
      items: [address({ id: 9, full_name: "Grace Hopper" })],
    });
    render(<AddressManager initial={[]} />);
    await user.click(screen.getByRole("button", { name: "Add address" }));
    await user.click(screen.getByRole("button", { name: "Save address" }));
    expect(screen.getByLabelText("Full name")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(api.addresses.create).not.toHaveBeenCalled();
    await fillAddress(user);
    await user.click(screen.getByRole("button", { name: "Save address" }));
    await waitFor(() => expect(api.addresses.create).toHaveBeenCalledTimes(1));
    expect(api.addresses.create.mock.calls[0]?.[0]).toMatchObject({
      full_name: "Grace Hopper",
      country_code: "US",
      is_default: false,
      line2: null,
    });
    expect(await screen.findByText("Saved addresses (1 of 10)")).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("Address added.");
  });

  it("maps server field errors onto the fields", async () => {
    const user = userEvent.setup();
    api.addresses.create.mockRejectedValue(
      problem(422, "validation_error", {
        fieldErrors: [
          { field: "body.postal_code", code: "string_pattern_mismatch" },
        ],
      }),
    );
    render(<AddressManager initial={[]} />);
    await user.click(screen.getByRole("button", { name: "Add address" }));
    await fillAddress(user);
    await user.click(screen.getByRole("button", { name: "Save address" }));
    expect(await screen.findByLabelText("Postal code")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
  });

  it("explains the address limit from the server", async () => {
    const user = userEvent.setup();
    api.addresses.create.mockRejectedValue(
      problem(409, "address_limit_reached"),
    );
    render(<AddressManager initial={[address()]} />);
    await user.click(screen.getByRole("button", { name: "Add address" }));
    await fillAddress(user);
    await user.click(screen.getByRole("button", { name: "Save address" }));
    expect(await screen.findByText(/up to 10 addresses/)).toBeVisible();
  });

  it("disables adding at the limit", () => {
    const full = Array.from({ length: 10 }, (_, i) =>
      address({ id: i + 1, is_default: i === 0 }),
    );
    render(<AddressManager initial={full} />);
    expect(screen.getByRole("button", { name: "Add address" })).toBeDisabled();
    expect(screen.getByText(/reached the limit of 10/)).toBeVisible();
  });

  it("edits an address", async () => {
    const user = userEvent.setup();
    api.addresses.update.mockResolvedValue(address());
    api.addresses.list.mockResolvedValue({
      items: [address({ city: "Leeds" })],
    });
    render(<AddressManager initial={[address()]} />);
    await user.click(screen.getByRole("button", { name: "Edit Ada Lovelace" }));
    expect(screen.getByLabelText("City")).toHaveValue("London");
    await user.clear(screen.getByLabelText("City"));
    await user.type(screen.getByLabelText("City"), "Leeds");
    await user.click(screen.getByRole("button", { name: "Save address" }));
    await waitFor(() => expect(api.addresses.update).toHaveBeenCalledTimes(1));
    expect(api.addresses.update.mock.calls[0]?.[0]).toBe(3);
    expect(api.addresses.update.mock.calls[0]?.[1]).toMatchObject({
      city: "Leeds",
    });
    expect(await screen.findByText(/Leeds/)).toBeVisible();
  });

  it("sets a default", async () => {
    const user = userEvent.setup();
    api.addresses.update.mockResolvedValue(address({ id: 4 }));
    api.addresses.list.mockResolvedValue({
      items: [address({ id: 4, full_name: "Bob", is_default: true })],
    });
    render(
      <AddressManager
        initial={[
          address(),
          address({ id: 4, full_name: "Bob", is_default: false }),
        ]}
      />,
    );
    await user.click(
      screen.getByRole("button", { name: "Set as default Bob" }),
    );
    expect(api.addresses.update).toHaveBeenCalledWith(4, { is_default: true });
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Bob is now your default address.",
    );
  });

  it("deletes after an inline confirmation", async () => {
    const user = userEvent.setup();
    api.addresses.remove.mockResolvedValue(undefined);
    api.addresses.list.mockResolvedValue({ items: [] });
    render(<AddressManager initial={[address()]} />);
    await user.click(
      screen.getByRole("button", { name: "Delete Ada Lovelace" }),
    );
    expect(api.addresses.remove).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Yes, delete" }));
    expect(api.addresses.remove).toHaveBeenCalledWith(3);
    expect(await screen.findByText("No saved addresses")).toBeVisible();
  });

  it("keeps the address and says so when deletion fails", async () => {
    const user = userEvent.setup();
    api.addresses.remove.mockRejectedValue(problem(404, "address_not_found"));
    render(<AddressManager initial={[address()]} />);
    await user.click(
      screen.getByRole("button", { name: "Delete Ada Lovelace" }),
    );
    await user.click(screen.getByRole("button", { name: "Yes, delete" }));
    expect(
      await screen.findByText("That address no longer exists."),
    ).toBeVisible();
  });
});

describe("ProfileForm", () => {
  it("validates and saves the display name", async () => {
    const user = userEvent.setup();
    api.profile.update.mockResolvedValue({
      email: "a@b.c",
      display_name: "Ada",
    });
    render(<ProfileForm displayName="Ada" />);
    await user.clear(screen.getByLabelText("Display name"));
    await user.click(screen.getByRole("button", { name: "Save name" }));
    expect(screen.getByLabelText("Display name")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(api.profile.update).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText("Display name"), "Ada L");
    await user.click(screen.getByRole("button", { name: "Save name" }));
    await waitFor(() =>
      expect(api.profile.update).toHaveBeenCalledWith("Ada L"),
    );
    expect(
      await screen.findByText("Your display name was saved."),
    ).toBeVisible();
    expect(router.refresh).toHaveBeenCalled();
  });

  it("shows a server validation error", async () => {
    const user = userEvent.setup();
    api.profile.update.mockRejectedValue(
      problem(422, "validation_error", {
        fieldErrors: [{ field: "body.display_name", code: "string_too_long" }],
      }),
    );
    render(<ProfileForm displayName="Ada" />);
    await user.click(screen.getByRole("button", { name: "Save name" }));
    expect(await screen.findByText("This value is too long.")).toBeVisible();
  });
});

const entry = (id: number, overrides = {}): WishlistEntry => ({
  product: {
    ...cartLine().product,
    product_id: id,
    name: `Item ${id}`,
    ...overrides,
  },
  added_at: "2026-12-01T10:00:00Z",
});

describe("WishlistView", () => {
  it("shows an empty state", () => {
    render(<WishlistView initial={[]} />);
    expect(screen.getByText("Your wishlist is empty")).toBeVisible();
  });

  it("removes an item and announces it", async () => {
    const user = userEvent.setup();
    api.wishlist.remove.mockResolvedValue({ items: [] });
    api.wishlist.list.mockResolvedValue({ items: [] });
    render(<WishlistView initial={[entry(1)]} />);
    await user.click(screen.getByRole("button", { name: "Remove: Item 1" }));
    expect(api.wishlist.remove).toHaveBeenCalledWith(1);
    expect(await screen.findByText("Your wishlist is empty")).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Removed Item 1 from your wishlist.",
    );
  });

  it("moves an item to the cart and refreshes the header", async () => {
    const user = userEvent.setup();
    api.wishlist.moveToCart.mockResolvedValue({});
    api.wishlist.list.mockResolvedValue({ items: [] });
    render(<WishlistView initial={[entry(1)]} />);
    await user.click(
      screen.getByRole("button", { name: "Move to cart: Item 1" }),
    );
    expect(api.wishlist.moveToCart).toHaveBeenCalledWith(1);
    await waitFor(() => expect(router.refresh).toHaveBeenCalled());
    expect(await screen.findByText("Your wishlist is empty")).toBeVisible();
  });

  it("disables move to cart for unavailable products and shows API errors", async () => {
    const user = userEvent.setup();
    api.wishlist.moveToCart.mockRejectedValue(
      problem(409, "insufficient_stock"),
    );
    render(
      <WishlistView
        initial={[entry(1), entry(2, { availability: "out_of_stock" })]}
      />,
    );
    expect(
      screen.getByRole("button", { name: "Move to cart: Item 2" }),
    ).toBeDisabled();
    await user.click(
      screen.getByRole("button", { name: "Move to cart: Item 1" }),
    );
    expect(await screen.findByText(/not available right now/)).toBeVisible();
    expect(screen.getByText("Item 1")).toBeVisible();
  });
});

describe("WishlistToggle", () => {
  it("adds and removes with a pressed state", async () => {
    const user = userEvent.setup();
    api.wishlist.add.mockResolvedValue({ items: [] });
    api.wishlist.remove.mockResolvedValue({ items: [] });
    render(
      <WishlistToggle productId={7} name="Vexel" initiallySaved={false} />,
    );
    const button = screen.getByRole("button", { name: "Wishlist: Vexel" });
    expect(button).toHaveAttribute("aria-pressed", "false");
    await user.click(button);
    expect(api.wishlist.add).toHaveBeenCalledWith(7);
    await waitFor(() => expect(button).toHaveAttribute("aria-pressed", "true"));
    await user.click(button);
    expect(api.wishlist.remove).toHaveBeenCalledWith(7);
    await waitFor(() =>
      expect(button).toHaveAttribute("aria-pressed", "false"),
    );
  });

  it("explains a full wishlist", async () => {
    const user = userEvent.setup();
    api.wishlist.add.mockRejectedValue(problem(409, "wishlist_full"));
    render(
      <WishlistToggle productId={7} name="Vexel" initiallySaved={false} />,
    );
    await user.click(screen.getByRole("button", { name: "Wishlist: Vexel" }));
    expect(await screen.findByText(/wishlist is full/)).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Wishlist: Vexel" }),
    ).toHaveAttribute("aria-pressed", "false");
  });
});
