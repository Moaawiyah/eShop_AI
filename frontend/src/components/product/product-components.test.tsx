import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { CompareProvider } from "@/components/compare/compare-provider";
import { detail } from "@/lib/catalog/test-fixtures";

import { Attribution } from "./attribution";
import { ImageGallery } from "./image-gallery";
import { ProductDetailView } from "./product-detail-view";
import { ReviewsSection } from "./reviews-section";
import { SpecTable } from "./spec-table";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn() }),
}));

const IMAGES = [
  {
    url: "/a.svg",
    alt_text: "Front",
    license: "CC0-1.0",
    attribution: "Synthetic",
  },
  {
    url: "/b.svg",
    alt_text: "Side",
    license: "CC0-1.0",
    attribution: "Synthetic",
  },
  {
    url: "/c.svg",
    alt_text: "Back",
    license: "CC-BY-4.0",
    attribution: "Someone",
  },
];

describe("ImageGallery", () => {
  it("shows the primary image with API alt text and labelled thumbnails", () => {
    render(<ImageGallery images={IMAGES} />);
    const group = screen.getByRole("group", { name: "Product images" });
    const thumbs = within(group).getAllByRole("button");
    expect(thumbs).toHaveLength(3);
    expect(thumbs[0]).toHaveAttribute("aria-pressed", "true");
    expect(thumbs[0]).toHaveAccessibleName("Show image 1 of 3: Front");
    expect(screen.getAllByAltText("Front").length).toBeGreaterThan(0);
  });

  it("selects a thumbnail with Enter", async () => {
    const user = userEvent.setup();
    render(<ImageGallery images={IMAGES} />);
    await user.tab();
    await user.tab();
    await user.keyboard("{Enter}");
    // First tab stop is the first thumbnail; Enter keeps it selected.
    expect(screen.getAllByAltText("Front").length).toBeGreaterThan(0);
    const second = screen.getByRole("button", { name: /image 2 of 3/ });
    second.focus();
    await user.keyboard("{Enter}");
    expect(second).toHaveAttribute("aria-pressed", "true");
    expect(screen.getAllByAltText("Side").length).toBeGreaterThan(0);
  });

  it("moves with arrow keys, wrapping, and Home/End", async () => {
    const user = userEvent.setup();
    render(<ImageGallery images={IMAGES} />);
    const thumbs = screen.getAllByRole("button");
    thumbs[0]?.focus();
    await user.keyboard("{ArrowRight}");
    expect(thumbs[1]).toHaveFocus();
    expect(thumbs[1]).toHaveAttribute("aria-pressed", "true");
    await user.keyboard("{End}");
    expect(thumbs[2]).toHaveFocus();
    await user.keyboard("{ArrowRight}");
    expect(thumbs[0]).toHaveFocus();
    await user.keyboard("{ArrowLeft}");
    expect(thumbs[2]).toHaveFocus();
    await user.keyboard("{Home}");
    expect(thumbs[0]).toHaveFocus();
  });

  it("omits thumbnails for a single image and copes with none", () => {
    const { rerender } = render(<ImageGallery images={IMAGES.slice(0, 1)} />);
    expect(screen.queryByRole("group")).toBeNull();
    rerender(<ImageGallery images={[]} />);
    expect(
      screen.getByRole("img", { name: "No image available" }),
    ).toBeInTheDocument();
  });
});

describe("SpecTable", () => {
  it("renders names and display values with units", () => {
    render(<SpecTable specifications={detail().specifications} />);
    const row = screen.getByRole("row", { name: /Memory/ });
    expect(within(row).getByRole("rowheader")).toHaveTextContent("Memory");
    expect(within(row).getByRole("cell")).toHaveTextContent("16 GB");
  });

  it("handles an empty list", () => {
    render(<SpecTable specifications={[]} />);
    expect(screen.getByText(/No specifications/)).toBeInTheDocument();
  });
});

describe("ReviewsSection", () => {
  it("labels demo reviews and shows text only", () => {
    const review = {
      ...detail().reviews[0]!,
      title: "<img src=x onerror=alert(1)>",
      body: "<script>alert(1)</script>",
    };
    const { container } = render(<ReviewsSection reviews={[review]} />);
    expect(
      screen.getByText("Demo review — synthetic data"),
    ).toBeInTheDocument();
    expect(container.querySelector("img, script")).toBeNull();
    expect(container).toHaveTextContent("<script>alert(1)</script>");
    expect(container).toHaveTextContent("September 17, 2025");
  });

  it("does not label non-demo reviews and handles none", () => {
    const real = { ...detail().reviews[0]!, is_demo: false };
    const { rerender } = render(<ReviewsSection reviews={[real]} />);
    expect(screen.queryByText(/Demo review/)).toBeNull();
    rerender(<ReviewsSection reviews={[]} />);
    expect(screen.getByText("No reviews yet.")).toBeInTheDocument();
  });
});

describe("Attribution and ProductDetailView", () => {
  it("shows the data source and unique image attribution with licence", () => {
    render(<Attribution images={IMAGES} />);
    expect(screen.getByText(/synthetic demo data/i)).toBeInTheDocument();
    expect(screen.getAllByText(/^Image:/)).toHaveLength(2);
    expect(screen.getByText(/licence: CC-BY-4.0/)).toBeInTheDocument();
  });

  it("composes the product page without stock counts, with add to cart", () => {
    const { container } = render(
      <CompareProvider>
        <ProductDetailView
          product={{ ...detail(), ...({ stock_quantity: 4321 } as object) }}
        />
      </CompareProvider>,
    );
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Vexel Strider 15 Gaming Laptop",
    );
    expect(screen.getByText("LC-GL-0001")).toBeInTheDocument();
    expect(screen.getByText("$1,499.99")).toBeInTheDocument();
    expect(screen.getByText(/^Save \d+%$/)).toBeInTheDocument();
    expect(screen.getByText("In stock")).toBeInTheDocument();
    expect(
      screen.getByRole("navigation", { name: "Breadcrumb" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /^Add to compare Vexel/ }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add to cart" })).toBeEnabled();
    expect(screen.getByLabelText("Quantity")).toHaveValue("1");
    expect(screen.queryByRole("button", { name: /wishlist/i })).toBeNull();
    expect(container.textContent).not.toContain("4321");
  });
});
