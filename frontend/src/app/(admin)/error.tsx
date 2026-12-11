"use client";

import StorefrontError from "../(storefront)/error";

/** Same boundary as the storefront: no error details are shown. */
export default function AdminError({ reset }: { reset: () => void }) {
  return <StorefrontError reset={reset} />;
}
