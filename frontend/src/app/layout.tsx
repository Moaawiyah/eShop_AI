import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import { Geist } from "next/font/google";
import type { ReactNode } from "react";

import { ThemeProvider } from "@/components/layout/theme-provider";

import "./globals.css";

// next/font downloads and self-hosts the font at build time; the browser
// makes no request to Google at runtime.
const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: { default: "eShop_AI", template: "%s · eShop_AI" },
  description:
    "eShop_AI is a portfolio demo of a cloud-native, AI-assisted electronics storefront. All payments are simulated.",
};

// The root layout reads the per-request CSP nonce, so every route renders per
// request (SHOP-082); allow that instead of failing the Cache Components prerender check.
export const instant = false;

export const viewport: Viewport = {
  colorScheme: "light dark",
};

export default async function RootLayout({
  children,
}: {
  children: ReactNode;
}) {
  // The per-request CSP nonce (src/proxy.ts). Reading request headers makes every
  // page render per request, which is what lets Next stamp the nonce on its scripts.
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  return (
    // suppressHydrationWarning: next-themes sets the theme class before hydration.
    <html lang="en" className={geistSans.variable} suppressHydrationWarning>
      <body className="min-h-dvh">
        <ThemeProvider nonce={nonce}>{children}</ThemeProvider>
      </body>
    </html>
  );
}
