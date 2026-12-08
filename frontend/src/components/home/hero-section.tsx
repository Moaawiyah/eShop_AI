import { Button } from "@/components/ui/button";

export function HeroSection() {
  return (
    <section
      aria-labelledby="hero-heading"
      className="bg-gradient-to-b from-accent/60 to-background"
    >
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-24">
        <p className="mb-4 text-sm font-semibold tracking-wide text-primary uppercase">
          Portfolio demo
        </p>
        <h1
          id="hero-heading"
          className="max-w-3xl text-display font-semibold text-balance"
        >
          Electronics, chosen with clarity.
        </h1>
        <p className="mt-6 max-w-2xl text-lg text-pretty text-muted-foreground">
          eShop_AI is an educational, cloud-native electronics storefront with
          synthetic demo data. Browse, search and compare the catalog, then try
          the cart and a simulated checkout: no real payment is ever taken.
        </p>
        <div className="mt-8">
          <Button asChild size="lg" className="h-11 px-5 text-base">
            <a href="#categories">Browse the categories</a>
          </Button>
        </div>
      </div>
    </section>
  );
}
