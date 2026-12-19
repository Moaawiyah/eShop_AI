import Link from "next/link";

import { Button } from "@/components/ui/button";

const SIZE = "h-11 px-5 text-base max-sm:w-full";

/**
 * The hero's buttons. The assistant can be switched off, so its button follows the public flag;
 * until the flag is known (`undefined`) an invisible copy keeps the space, so nothing shifts.
 */
export function HeroActions({ assistant }: { assistant?: boolean }) {
  return (
    <div className="mt-6 flex flex-wrap gap-3">
      {assistant === false ? null : (
        <Button
          asChild
          size="lg"
          className={assistant ? SIZE : `invisible ${SIZE}`}
        >
          <Link href="/assistant">Ask the assistant</Link>
        </Button>
      )}
      <Button
        asChild
        size="lg"
        variant={assistant === false ? "default" : "outline"}
        className={SIZE}
      >
        <a href="#products">See products</a>
      </Button>
    </div>
  );
}
