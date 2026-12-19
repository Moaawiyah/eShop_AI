"use client";

import { Pause, Play } from "lucide-react";
import Image from "next/image";
import { type CSSProperties, useState } from "react";

import "@/components/motion/depth.css";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** Back to front. `lift` is the distance from the background in px; delays keep them out of step. */
const OBJECTS = [
  { name: "laptop", lift: 20, duration: "3.6s", delay: "-1.2s" },
  { name: "tablet", lift: 60, duration: "3.1s", delay: "-2.4s" },
  { name: "headphones", lift: 90, duration: "2.7s", delay: "-0.6s" },
  { name: "gamepad", lift: 130, duration: "2.4s", delay: "-1.8s" },
] as const;

function Drawing({ name }: { name: string }) {
  return (
    <Image
      src={`/demo/scene/${name}.svg`}
      alt=""
      fill
      // Static SVGs of about 1 KB each; the optimizer does not process SVG.
      unoptimized
      loading="eager"
    />
  );
}

/** Decorative products floating at different depths. Turns with the nearest `PointerTilt`. */
export function HeroScene({ className }: { className?: string }) {
  const [paused, setPaused] = useState(false);
  return (
    <div className={cn("depth-scene", className)} data-paused={paused}>
      <div className="depth-space" aria-hidden="true">
        <div className="depth-layer" style={{ "--depth": 0 } as CSSProperties}>
          <Drawing name="shadows" />
        </div>
        {OBJECTS.map(({ name, lift, duration, delay }) => (
          <div
            key={name}
            className="depth-layer"
            style={{ "--depth": lift } as CSSProperties}
          >
            <div
              className="depth-float absolute inset-0"
              style={{ animationDuration: duration, animationDelay: delay }}
            >
              <Drawing name={name} />
            </div>
          </div>
        ))}
      </div>
      {/* Movement that runs longer than five seconds needs a way to stop it (WCAG 2.2.2). */}
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label={paused ? "Play animation" : "Pause animation"}
        onClick={() => setPaused(!paused)}
        className="pointer-events-auto absolute right-1 bottom-1 size-11 motion-reduce:hidden"
      >
        {paused ? <Play aria-hidden="true" /> : <Pause aria-hidden="true" />}
      </Button>
    </div>
  );
}
