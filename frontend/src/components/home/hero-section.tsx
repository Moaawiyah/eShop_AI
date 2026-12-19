import { Card } from "@astryxdesign/core/Card";
import { Heading } from "@astryxdesign/core/Heading";
import { Text } from "@astryxdesign/core/Text";
import Link from "next/link";

import { PointerTilt } from "@/components/motion/pointer-tilt";
import { Button } from "@/components/ui/button";

import { HeroScene } from "./hero-scene";

export function HeroSection() {
  return (
    <section
      aria-labelledby="hero-heading"
      className="mx-auto max-w-6xl px-4 pt-4 pb-2 sm:px-6 sm:pt-6"
    >
      <PointerTilt>
        <Card
          variant="blue"
          padding={0}
          className="grid items-center overflow-hidden md:grid-cols-[1.1fr_1fr]"
        >
          <div className="px-5 py-8 sm:px-10 sm:py-10">
            <Heading
              level={1}
              type="display-1"
              id="hero-heading"
              textWrap="balance"
              className="tracking-tight"
            >
              Laptops, phones, audio and more
            </Heading>
            <Text
              as="p"
              display="block"
              type="large"
              color="secondary"
              textWrap="pretty"
              className="mt-4"
            >
              Compare specifications side by side, or ask the shopping
              assistant. This is a demo store: products are synthetic and no
              payment is taken.
            </Text>
            <div className="mt-6 flex flex-wrap gap-3">
              <Button
                asChild
                size="lg"
                className="h-11 px-5 text-base max-sm:w-full"
              >
                <Link href="/assistant">Ask the assistant</Link>
              </Button>
              <Button
                asChild
                size="lg"
                variant="outline"
                className="h-11 px-5 text-base max-sm:w-full"
              >
                <a href="#products">See products</a>
              </Button>
            </div>
          </div>
          <HeroScene className="w-full self-end max-md:-mt-12" />
        </Card>
      </PointerTilt>
    </section>
  );
}
