import { SparklesIcon } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";

/** Search-page entry point to the assistant (shown only when the flag is on). */
export function AskAssistantLink() {
  return (
    <Button asChild variant="outline" size="lg" className="mt-3">
      <Link href="/assistant">
        <SparklesIcon aria-hidden="true" />
        Ask the assistant
      </Link>
    </Button>
  );
}
