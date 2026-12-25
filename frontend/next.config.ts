import type { NextConfig } from "next";

import { securityHeaders } from "./src/lib/security/headers";

const nextConfig: NextConfig = {
  // Self-contained server output; consumed by the container image (SHOP-122).
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  // Scaffold defaults for this Next.js release; kept as generated.
  // No page uses the image optimizer (every <Image> is `unoptimized`), so the publicly
  // reachable `/_next/image` endpoint is switched off.
  images: { unoptimized: true },
  cacheComponents: true,
  partialPrefetching: true,
  // Bounds the in-memory cache of each frontend instance, which also holds the `"use cache"`
  // entries of the public catalog reads (src/lib/catalog/server.ts; LRU eviction). Entries are a
  // few KB (a product) to about 30 KB (a listing page) and live at most 10 s (the category tree
  // 5 min), so 16 MiB is ample; an explicit value keeps the bound visible instead of the 50 MB
  // default and a flood of distinct filter combinations cannot grow it beyond it.
  cacheMaxMemorySize: 16 * 1024 * 1024,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: securityHeaders(),
      },
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
