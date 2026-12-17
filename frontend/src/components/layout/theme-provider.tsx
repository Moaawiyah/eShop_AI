"use client";

import { ThemeProvider as NextThemesProvider } from "next-themes";
import type { ReactNode } from "react";

/** Light, dark or system theme, applied as a class on `<html>` without flash. */
export function ThemeProvider({
  children,
  nonce,
}: {
  children: ReactNode;
  /** CSP nonce for the inline no-flash theme script. */
  nonce?: string;
}) {
  return (
    <NextThemesProvider
      attribute="class"
      defaultTheme="system"
      enableSystem
      disableTransitionOnChange
      nonce={nonce}
    >
      {children}
    </NextThemesProvider>
  );
}
