import type { DataSource, Image } from "@/lib/api/models";
import {
  formatVerifiedOn,
  httpsUrl,
  licenceInfo,
} from "@/lib/catalog/external";

const LINK = "underline underline-offset-4 hover:text-foreground";

/** External links: https only, no referrer or opener. Anything else is plain text. */
export function ExternalLink({
  href,
  children,
  label,
}: {
  href: string | null | undefined;
  children: string;
  label?: string;
}) {
  const safe = httpsUrl(href);
  if (!safe) return <>{children}</>;
  return (
    <a
      href={safe}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={label}
      className={LINK}
    >
      {children}
    </a>
  );
}

function uniqueImages(images: readonly Image[]): Image[] {
  return [
    ...new Map(
      images.map((image) => [
        `${image.attribution}|${image.license}|${image.source_page_url ?? ""}`,
        image,
      ]),
    ).values(),
  ];
}

function Photograph({ image }: { image: Image }) {
  const { label, href } = licenceInfo(image.license);
  return (
    <li>
      Photograph: {image.attribution}. Licence:{" "}
      <ExternalLink href={href}>{label}</ExternalLink>.
      {httpsUrl(image.source_page_url) ? (
        <>
          {" "}
          <ExternalLink
            href={image.source_page_url}
            label="Photograph source page"
          >
            Source page
          </ExternalLink>
          .
        </>
      ) : null}
    </li>
  );
}

function RealSources({
  images,
  dataSource,
  brandName,
}: {
  images: readonly Image[];
  dataSource: DataSource;
  brandName?: string;
}) {
  const photos = uniqueImages(images);
  const owner = brandName ? brandName : "the manufacturer";
  return (
    <>
      <p>
        Product details verified against{" "}
        <ExternalLink href={dataSource.url}>{dataSource.name}</ExternalLink> on{" "}
        {formatVerifiedOn(dataSource.verified_on)}.
      </p>
      <p>
        Prices, stock, payments and delivery are simulated. This demo is not
        affiliated with or endorsed by {owner}.
      </p>
      {photos.length > 0 ? (
        <>
          <ul className="list-none space-y-1">
            {photos.map((image) => (
              <Photograph
                key={`${image.attribution}|${image.license}|${image.source_page_url ?? ""}`}
                image={image}
              />
            ))}
          </ul>
          <p>Photographs were resized and re-encoded for this store.</p>
        </>
      ) : null}
    </>
  );
}

/**
 * Data source and image attribution. A verified real product names its source, the simulated
 * commerce and each photograph's author and licence; synthetic products keep the demo notice.
 */
export function Attribution({
  images,
  dataSource,
  brandName,
}: {
  images: readonly Image[];
  dataSource?: DataSource | null;
  brandName?: string;
}) {
  const lines = [
    ...new Map(
      images.map((image) => [`${image.attribution}|${image.license}`, image]),
    ).values(),
  ];
  return (
    <section
      aria-labelledby="attribution-heading"
      className="space-y-1 text-xs text-muted-foreground"
    >
      <h2 id="attribution-heading" className="font-semibold text-foreground">
        Sources and attribution
      </h2>
      {dataSource ? (
        <RealSources
          images={images}
          dataSource={dataSource}
          brandName={brandName}
        />
      ) : (
        <>
          <p>
            Data source: synthetic demo data. Product details, prices and
            reviews are generated for this portfolio project and do not describe
            real products.
          </p>
          {lines.map((image) => (
            <p key={`${image.attribution}|${image.license}`}>
              Image: {image.attribution} (licence: {image.license})
            </p>
          ))}
        </>
      )}
    </section>
  );
}
