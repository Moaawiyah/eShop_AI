import type { Image } from "@/lib/api/models";

/** Image attribution/licence from the API, plus the data-source line. */
export function Attribution({ images }: { images: readonly Image[] }) {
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
      <p>
        Data source: synthetic demo data. Product details, prices and reviews
        are generated for this portfolio project and do not describe real
        products.
      </p>
      {lines.map((image) => (
        <p key={`${image.attribution}|${image.license}`}>
          Image: {image.attribution} (licence: {image.license})
        </p>
      ))}
    </section>
  );
}
