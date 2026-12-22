import { Card } from "@astryxdesign/core/Card";
import { Heading } from "@astryxdesign/core/Heading";
import { Text } from "@astryxdesign/core/Text";
import type { ReactNode } from "react";

import {
  RealworldOnly,
  SyntheticOnly,
} from "@/components/catalog/profile-context";
import { PointerTilt } from "@/components/motion/pointer-tilt";

import {
  NO_AFFILIATION_NOTICE,
  REALWORLD_NOTICE,
} from "@/lib/catalog/profile-text";

import { HeroScene } from "./hero-scene";

export function HeroSection({ actions }: { actions?: ReactNode }) {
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
            <SyntheticOnly>
              <Text
                as="p"
                display="block"
                type="large"
                color="secondary"
                textWrap="pretty"
                className="mt-4"
              >
                Compare specifications side by side. This is a demo store:
                products are synthetic and no payment is taken.
              </Text>
            </SyntheticOnly>
            <RealworldOnly>
              <Text
                as="p"
                display="block"
                type="large"
                color="secondary"
                textWrap="pretty"
                className="mt-4"
              >
                Compare real products side by side. {REALWORLD_NOTICE}
              </Text>
              <Text
                as="p"
                display="block"
                type="supporting"
                color="secondary"
                className="mt-2"
              >
                {NO_AFFILIATION_NOTICE}
              </Text>
            </RealworldOnly>
            {actions}
          </div>
          <HeroScene className="w-full self-end max-md:-mt-12" />
        </Card>
      </PointerTilt>
    </section>
  );
}
