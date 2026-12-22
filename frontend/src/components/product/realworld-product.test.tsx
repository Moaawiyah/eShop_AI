import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ReactElement } from "react";

import { CatalogProfileProvider } from "@/components/catalog/profile-context";
import type { DataSource, Image, Specification } from "@/lib/api/models";
import type { CatalogProfile } from "@/lib/catalog/profile";
import { detail } from "@/lib/catalog/test-fixtures";
import { CompareProvider } from "@/components/compare/compare-provider";

import { Attribution } from "./attribution";
import { ProductDetailView } from "./product-detail-view";
import { SpecTable } from "./spec-table";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn() }),
}));

const SOURCE: DataSource = {
  name: "Apple Support specifications",
  url: "https://support.apple.com/en-us/111872",
  verified_on: "2026-12-22",
};

const PHOTO: Image = {
  url: "/api/v1/media/products/1/a.webp",
  alt_text: "Front",
  license: "cc-by-sa-4.0",
  attribution: "Jane Photographer",
  source_page_url: "https://commons.wikimedia.org/wiki/File:Front.jpg",
};

function view(profile: CatalogProfile, ui: ReactElement) {
  return render(
    <CatalogProfileProvider profile={profile}>
      <CompareProvider>{ui}</CompareProvider>
    </CatalogProfileProvider>,
  );
}

describe("Attribution with a data source", () => {
  it("names the source, the date, the simulation and the brand", () => {
    render(<Attribution images={[]} dataSource={SOURCE} brandName="Apple" />);
    const link = screen.getByRole("link", {
      name: "Apple Support specifications",
    });
    expect(link).toHaveAttribute("href", SOURCE.url);
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText(/verified against/)).toHaveTextContent(
      "on December 22, 2026.",
    );
    expect(
      screen.getByText(
        "Prices, stock, payments and delivery are simulated. This demo is not affiliated with or endorsed by Apple.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/synthetic demo data/)).toBeNull();
    expect(screen.queryByText(/resized/)).toBeNull();
  });

  it("credits each photograph with author, licence deed and source page", () => {
    render(
      <Attribution
        images={[PHOTO, { ...PHOTO }]}
        dataSource={SOURCE}
        brandName="Apple"
      />,
    );
    const items = screen.getAllByRole("listitem");
    expect(items).toHaveLength(1);
    expect(items[0]).toHaveTextContent("Jane Photographer");
    expect(
      within(items[0]!).getByRole("link", { name: "CC BY-SA 4.0" }),
    ).toHaveAttribute(
      "href",
      "https://creativecommons.org/licenses/by-sa/4.0/",
    );
    expect(
      within(items[0]!).getByRole("link", { name: "Photograph source page" }),
    ).toHaveAttribute("href", PHOTO.source_page_url);
    expect(screen.getByText(/resized/)).toBeInTheDocument();
  });

  it("renders public domain as text and an unknown licence without a link", () => {
    render(
      <Attribution
        images={[
          { ...PHOTO, license: "public-domain", attribution: "A" },
          { ...PHOTO, license: "weird-licence", attribution: "B" },
        ]}
        dataSource={SOURCE}
      />,
    );
    const items = screen.getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Licence: Public domain.");
    expect(items[1]).toHaveTextContent("Licence: weird-licence.");
    expect(screen.queryByRole("link", { name: "Public domain" })).toBeNull();
    expect(screen.queryByRole("link", { name: "weird-licence" })).toBeNull();
    expect(
      screen.getByText(/endorsed by the manufacturer/),
    ).toBeInTheDocument();
  });

  it("never links unsafe URLs", () => {
    const { container } = render(
      <Attribution
        images={[{ ...PHOTO, source_page_url: "javascript:alert(1)" }]}
        dataSource={{ ...SOURCE, url: "http://insecure.example/spec" }}
        brandName="Apple"
      />,
    );
    expect(screen.queryAllByRole("link")).toHaveLength(1); // only the CC deed
    expect(container).toHaveTextContent(
      "verified against Apple Support specifications on",
    );
    expect(screen.queryByText("Source page")).toBeNull();
  });

  it("keeps the synthetic text exactly when data_source is missing", () => {
    const images = [{ ...PHOTO, license: "CC0-1.0", attribution: "Synthetic" }];
    const { container } = render(
      <Attribution images={images} dataSource={null} />,
    );
    expect(container).toHaveTextContent(
      "Data source: synthetic demo data. Product details, prices and reviews are generated for this portfolio project and do not describe real products.",
    );
    expect(
      screen.getByText("Image: Synthetic (licence: CC0-1.0)"),
    ).toBeInTheDocument();
    expect(screen.queryAllByRole("link")).toHaveLength(0);
  });
});

const spec = (key: string, source_url: string | null): Specification => ({
  key,
  name: key.toUpperCase(),
  value: key,
  unit: null,
  display: `value ${key}`,
  source_url,
});

describe("SpecTable sources and identifiers", () => {
  it("lists one shared source below the table instead of a link per row", () => {
    const url = "https://support.apple.com/en-us/111872";
    render(<SpecTable specifications={[spec("a", url), spec("b", url)]} />);
    expect(
      screen.getByRole("heading", { name: "Specification sources" }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.queryByRole("link", { name: /^Source for/ })).toBeNull();
  });

  it("offers an accessible source link per row when sources differ", () => {
    render(
      <SpecTable
        specifications={[
          spec("a", "https://one.example/a"),
          spec("b", "https://two.example/b"),
          spec("c", "http://unsafe.example/c"),
          spec("d", null),
        ]}
      />,
    );
    const link = screen.getByRole("link", { name: "Source for A" });
    expect(link).toHaveTextContent("source");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getAllByRole("link")).toHaveLength(2);
    expect(
      screen.queryByRole("heading", { name: "Specification sources" }),
    ).toBeNull();
  });

  it("shows MPN and GTIN only when given, and no sources for synthetic specs", () => {
    const { unmount } = render(
      <SpecTable
        specifications={[spec("a", null)]}
        identifiers={{ mpn: "MTP13", gtin: "0194253000000" }}
      />,
    );
    expect(screen.getByRole("row", { name: /MPN.*MTP13/ })).toBeInTheDocument();
    expect(
      screen.getByRole("row", { name: /GTIN.*0194253000000/ }),
    ).toBeInTheDocument();
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    unmount();
    render(
      <SpecTable
        specifications={[spec("a", null)]}
        identifiers={{ mpn: "MTP13", gtin: null }}
      />,
    );
    expect(screen.getByRole("row", { name: /MPN/ })).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /GTIN/ })).toBeNull();
  });

  it("still says so when there is nothing to show", () => {
    render(<SpecTable specifications={[]} />);
    expect(
      screen.getByText(/No specifications are listed/),
    ).toBeInTheDocument();
  });
});

describe("ProductDetailView by profile", () => {
  const real = detail({
    rating: { average: null, count: 0 },
    reviews: [],
    images: [PHOTO],
    mpn: "MTP13",
    gtin: "0194253000000",
    data_source: SOURCE,
    specifications: [spec("a", "https://support.apple.com/en-us/111872")],
  });

  it("realworld: no rating, no reviews section, labels, sources and identifiers", () => {
    view("realworld", <ProductDetailView product={real} />);
    expect(screen.queryByText(/No reviews yet/)).toBeNull();
    expect(
      screen.queryByRole("heading", { name: "Customer reviews" }),
    ).toBeNull();
    expect(screen.queryByText(/synthetic demo content/)).toBeNull();
    expect(screen.getByText("Simulated price and stock")).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /MPN.*MTP13/ })).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Apple Support specifications" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "CC BY-SA 4.0" }),
    ).toBeInTheDocument();
  });

  it("realworld without a data_source falls back to the synthetic attribution text", () => {
    view(
      "realworld",
      <ProductDetailView product={{ ...real, data_source: null }} />,
    );
    expect(screen.getByText(/synthetic demo data/)).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /MPN/ })).toBeNull();
  });

  it("synthetic: reviews and rating stay, no labels", () => {
    view("synthetic", <ProductDetailView product={detail()} />);
    expect(
      screen.getByRole("heading", { name: "Customer reviews" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Rated 4\.0 out of 5/)).toBeInTheDocument();
    expect(screen.queryByText("Simulated price and stock")).toBeNull();
  });
});
