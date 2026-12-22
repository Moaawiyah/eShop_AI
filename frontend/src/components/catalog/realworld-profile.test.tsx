import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ReactElement } from "react";

import { ProductRecommendations } from "@/components/assistant/product-recommendations";
import { CartLineItem } from "@/components/cart/cart-line-item";
import { CartSummary } from "@/components/cart/cart-summary";
import { OrderSummary } from "@/components/checkout/order-summary";
import { CompareProvider } from "@/components/compare/compare-provider";
import { CompareTable } from "@/components/compare/compare-table";
import { HeroSection } from "@/components/home/hero-section";
import { SiteFooter } from "@/components/layout/site-footer";
import { OrderConfirmation } from "@/components/orders/order-confirmation";
import { OrderDetailView } from "@/components/orders/order-detail-view";
import { WishlistView } from "@/components/wishlist/wishlist-view";
import { assistantProduct } from "@/lib/assistant/test-fixtures";
import type { CatalogProfile } from "@/lib/catalog/profile";
import {
  REALWORLD_DESCRIPTION,
  SYNTHETIC_DESCRIPTION,
  siteDescription,
} from "@/lib/catalog/profile-text";
import { detail, product } from "@/lib/catalog/test-fixtures";
import {
  cart,
  cartLine,
  order,
  orderDetail,
} from "@/lib/commerce/test-fixtures";
import { EMPTY_STATE } from "@/lib/catalog/listing-state";
import { facets } from "@/lib/catalog/test-fixtures";

import { FilterPanel } from "./listing/filter-panel";
import { SortSelect } from "./listing/sort-select";
import { CatalogProfileProvider } from "./profile-context";
import { ProductCard } from "./product-card";
import { ProductImage } from "./product-image";
import { RatingSummary } from "./rating-summary";
import { SimulatedNote } from "./simulated-note";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
}));
vi.mock("@/lib/commerce/api", () => ({
  ordersApi: { cancel: vi.fn() },
  wishlistApi: { list: vi.fn(), moveToCart: vi.fn(), remove: vi.fn() },
}));

const NOTE = "Simulated price and stock";

function inProfile(profile: CatalogProfile, ui: ReactElement) {
  return render(
    <CatalogProfileProvider profile={profile}>{ui}</CatalogProfileProvider>,
  );
}

describe("rating display", () => {
  const rated = { average: 4.2, count: 5 };
  const unrated = { average: null, count: 0 };

  it("synthetic: stars and 'No reviews yet' as before", () => {
    const { unmount } = render(<RatingSummary rating={rated} />);
    expect(screen.getByText(/Rated 4\.2 out of 5/)).toBeInTheDocument();
    unmount();
    render(<RatingSummary rating={unrated} />);
    expect(screen.getByText("No reviews yet")).toBeInTheDocument();
  });

  it("realworld: nothing at all, rated or not", () => {
    const { container, unmount } = inProfile(
      "realworld",
      <RatingSummary rating={unrated} />,
    );
    expect(container).toBeEmptyDOMElement();
    expect(screen.queryByText(/No reviews yet/)).toBeNull();
    unmount();
    const second = inProfile("realworld", <RatingSummary rating={rated} />);
    expect(second.container).toBeEmptyDOMElement();
  });
});

describe("product card", () => {
  it("realworld: simulated label, no rating row", () => {
    inProfile(
      "realworld",
      <ProductCard
        product={product({ rating: { average: null, count: 0 } })}
      />,
    );
    expect(screen.getByText(NOTE)).toBeInTheDocument();
    expect(screen.queryByText(/No reviews yet/)).toBeNull();
  });

  it("synthetic: unchanged, no label", () => {
    render(<ProductCard product={product()} />);
    expect(screen.queryByText(NOTE)).toBeNull();
    expect(screen.getByText(/Rated 4\.0 out of 5/)).toBeInTheDocument();
  });

  it("SimulatedNote renders nothing outside realworld and honours custom text", () => {
    const { container } = render(<SimulatedNote />);
    expect(container).toBeEmptyDOMElement();
    inProfile("realworld", <SimulatedNote text="Custom text" />);
    expect(screen.getByText("Custom text")).toBeInTheDocument();
  });
});

describe("ProductImage", () => {
  it("synthetic keeps 'No image available'", () => {
    render(<ProductImage image={null} sizes="100px" />);
    expect(
      screen.getByRole("img", { name: "No image available" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("No verified photo")).toBeNull();
  });

  it("realworld shows a visible 'No verified photo' label", () => {
    inProfile("realworld", <ProductImage image={null} sizes="100px" />);
    expect(screen.getByText("No verified photo")).toBeVisible();
    expect(
      screen.queryByRole("img", { name: "No image available" }),
    ).toBeNull();
  });

  it("realworld small slots show the icon with an accessible name", () => {
    inProfile("realworld", <ProductImage image={null} sizes="56px" compact />);
    expect(
      screen.getByRole("img", { name: "No verified photo available" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("No verified photo")).toBeNull();
  });

  it("realworld treats an unsafe URL as a missing photograph", () => {
    const image = {
      url: "//evil.test/x.png",
      alt_text: "x",
      license: "",
      attribution: "",
    };
    inProfile("realworld", <ProductImage image={image} sizes="100px" />);
    expect(screen.getByText("No verified photo")).toBeInTheDocument();
  });

  it("shows stored photographs whole on a neutral background", () => {
    const image = {
      url: "/api/v1/media/products/1/a.webp",
      alt_text: "Front view",
      license: "cc-by-4.0",
      attribution: "A. Author",
    };
    inProfile(
      "realworld",
      <div style={{ position: "relative" }}>
        <ProductImage image={image} sizes="100px" />
      </div>,
    );
    const img = screen.getByRole("img", { name: "Front view" });
    expect(img).toHaveClass("object-contain");
    expect(img).not.toHaveClass("object-cover");
    expect(img.parentElement).toHaveClass("bg-white");
  });

  it("keeps cropping behaviour for demo artwork", () => {
    const image = {
      url: "/demo/placeholders/audio.svg",
      alt_text: "Demo",
      license: "CC0-1.0",
      attribution: "x",
    };
    render(<ProductImage image={image} sizes="100px" />);
    expect(screen.getByRole("img", { name: "Demo" })).toHaveClass(
      "object-cover",
    );
  });
});

describe("listing controls", () => {
  const route = { type: "category", slug: "laptops" } as const;

  it("synthetic offers the rating filter and the Top rated sort", () => {
    render(
      <>
        <FilterPanel route={route} state={EMPTY_STATE} facets={facets()} />
        <SortSelect route={route} state={EMPTY_STATE} />
      </>,
    );
    expect(screen.getByText("Minimum rating")).toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "Top rated" }),
    ).toBeInTheDocument();
  });

  it("realworld hides both even if the facet still lists values", () => {
    inProfile(
      "realworld",
      <>
        <FilterPanel route={route} state={EMPTY_STATE} facets={facets()} />
        <SortSelect route={route} state={EMPTY_STATE} />
      </>,
    );
    expect(screen.queryByText("Minimum rating")).toBeNull();
    expect(screen.queryByRole("option", { name: "Top rated" })).toBeNull();
    expect(screen.getByRole("option", { name: "Newest" })).toBeInTheDocument();
  });
});

describe("comparison", () => {
  const a = detail({ rating: { average: null, count: 0 } });
  const b = detail({
    slug: "other",
    name: "Other",
    specifications: [a.specifications[0]!],
    rating: { average: null, count: 0 },
  });

  it("realworld: simulated label, 'Not stated', no rating row", () => {
    inProfile(
      "realworld",
      <CompareProvider>
        <CompareTable products={[a, b]} />
      </CompareProvider>,
    );
    expect(screen.getAllByText(NOTE)).toHaveLength(2);
    expect(screen.getByText("Not stated")).toBeVisible();
    expect(screen.queryByText(/No reviews yet/)).toBeNull();
  });

  it("synthetic: 'Not specified' for screen readers and no label", () => {
    render(
      <CompareProvider>
        <CompareTable products={[detail(), b]} />
      </CompareProvider>,
    );
    expect(screen.queryByText(NOTE)).toBeNull();
    expect(screen.queryByText("Not stated")).toBeNull();
    expect(screen.getByText("Not specified")).toBeInTheDocument();
  });
});

describe("simulated labels in commerce views", () => {
  const line = cartLine();

  it("cart line and summary", () => {
    inProfile(
      "realworld",
      <>
        <ul>
          <CartLineItem
            line={line}
            busy={false}
            onQuantity={vi.fn()}
            onRemove={vi.fn()}
          />
        </ul>
        <CartSummary cart={cart()} signedIn />
      </>,
    );
    expect(screen.getByText(NOTE)).toBeInTheDocument();
    expect(
      screen.getByText("Prices, stock, payments and delivery are simulated."),
    ).toBeInTheDocument();
  });

  it("cart is unchanged in synthetic", () => {
    render(
      <>
        <ul>
          <CartLineItem
            line={line}
            busy={false}
            onQuantity={vi.fn()}
            onRemove={vi.fn()}
          />
        </ul>
        <CartSummary cart={cart()} signedIn />
      </>,
    );
    expect(screen.queryByText(NOTE)).toBeNull();
    expect(screen.queryByText(/are simulated\.$/)).toBeNull();
  });

  it("checkout summary", () => {
    inProfile("realworld", <OrderSummary cart={cart()} method="standard" />);
    expect(
      screen.getByText("Prices, stock, payments and delivery are simulated."),
    ).toBeInTheDocument();
  });

  it("wishlist", () => {
    inProfile(
      "realworld",
      <WishlistView initial={[{ product: line.product } as never]} />,
    );
    expect(screen.getByText(NOTE)).toBeInTheDocument();
  });

  it("order confirmation and order detail keep the payment notice and add the label", () => {
    const text =
      /Prices, stock, payment and delivery of this order are simulated/;
    const first = inProfile(
      "realworld",
      <OrderConfirmation order={orderDetail()} />,
    );
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(
      screen.getByText(/Payments are simulated\. No real payment/),
    ).toBeInTheDocument();
    first.unmount();
    const second = inProfile(
      "realworld",
      <OrderDetailView order={orderDetail()} />,
    );
    expect(screen.getByText(text)).toBeInTheDocument();
    second.unmount();
    render(<OrderDetailView order={orderDetail()} />);
    expect(screen.queryByText(text)).toBeNull();
    expect(order().order_number).toBeTruthy();
  });

  it("assistant recommendations: one line above the list and a label on each card", () => {
    inProfile(
      "realworld",
      <ProductRecommendations products={[assistantProduct()]} />,
    );
    const list = screen.getByRole("list", { name: "Recommended products" });
    expect(
      screen.getByText("Prices and stock shown here are simulated."),
    ).toBeInTheDocument();
    expect(within(list).getByText(NOTE)).toBeInTheDocument();
  });

  it("assistant recommendations are unchanged in synthetic", () => {
    render(<ProductRecommendations products={[assistantProduct()]} />);
    expect(screen.queryByText(/are simulated\.$/)).toBeNull();
    expect(screen.queryByText(NOTE)).toBeNull();
  });
});

describe("site-wide notices", () => {
  it("footer, realworld", () => {
    inProfile("realworld", <SiteFooter />);
    expect(
      screen.getByText(
        /Real product information from cited sources\. Prices, stock, orders, payments and delivery are simulated\. No product is sold here\./,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Brand and product names belong to their owners/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/All data is synthetic/)).toBeNull();
  });

  it("footer, synthetic", () => {
    render(<SiteFooter />);
    expect(screen.getByText(/All data is synthetic/)).toBeInTheDocument();
    expect(screen.queryByText(/Real product information/)).toBeNull();
  });

  it("hero, realworld", () => {
    inProfile("realworld", <HeroSection />);
    expect(
      screen.getByText(/Real product information from cited sources/),
    ).toBeInTheDocument();
    expect(screen.getByText(/belong to their owners/)).toBeInTheDocument();
    expect(screen.queryByText(/products are synthetic/)).toBeNull();
  });

  it("hero, synthetic", () => {
    render(<HeroSection />);
    expect(
      screen.getByText(
        /This is a demo store: products are synthetic and no payment is taken\./,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Real product information/)).toBeNull();
  });

  it("root description follows the profile", () => {
    expect(siteDescription("synthetic")).toBe(SYNTHETIC_DESCRIPTION);
    expect(siteDescription("realworld")).toBe(REALWORLD_DESCRIPTION);
    expect(REALWORLD_DESCRIPTION).toContain("No product is sold here.");
    expect(SYNTHETIC_DESCRIPTION).toBe(
      "eShop_AI is a portfolio demo of a cloud-native, AI-assisted electronics storefront. All payments are simulated.",
    );
  });
});
