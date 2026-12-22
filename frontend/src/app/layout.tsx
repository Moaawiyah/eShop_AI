import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import { Geist } from "next/font/google";
import type { ReactNode } from "react";

import { CatalogProfileProvider } from "@/components/catalog/profile-context";
import { ThemeProvider } from "@/components/layout/theme-provider";
import { siteDescription } from "@/lib/catalog/profile-text";
import { getCatalogProfile } from "@/lib/config/server";

import "./globals.css";

// next/font downloads and self-hosts the font at build time; the browser
// makes no request to Google at runtime.
const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

/** The description follows the catalog profile; the profile is read from the environment per request. */
export function generateMetadata(): Metadata {
  return {
    title: { default: "eShop_AI", template: "%s · eShop_AI" },
    description: siteDescription(getCatalogProfile()),
  };
}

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
  // Plain environment read: no backend call, so it adds nothing to the first HTML chunk.
  const profile = getCatalogProfile();
  return (
    // suppressHydrationWarning: next-themes sets the theme class before hydration.
    <html lang="en" className={geistSans.variable} suppressHydrationWarning>
      <body className="min-h-dvh">
        <CatalogProfileProvider profile={profile}>
          <ThemeProvider nonce={nonce}>{children}</ThemeProvider>
        </CatalogProfileProvider>
      </body>
    </html>
  );
}
