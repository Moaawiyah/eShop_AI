"use client";

import { createContext, useContext, type ReactNode } from "react";

import { DEFAULT_PROFILE, type CatalogProfile } from "@/lib/catalog/profile";

const ProfileContext = createContext<CatalogProfile>(DEFAULT_PROFILE);

/**
 * Makes the catalog profile known to client components. The root layout reads it from the server
 * configuration; without a provider the profile is `synthetic`.
 */
export function CatalogProfileProvider({
  profile,
  children,
}: {
  profile: CatalogProfile;
  children: ReactNode;
}) {
  return (
    <ProfileContext.Provider value={profile}>
      {children}
    </ProfileContext.Provider>
  );
}

export function useCatalogProfile(): CatalogProfile {
  return useContext(ProfileContext);
}

export function useIsRealworld(): boolean {
  return useCatalogProfile() === "realworld";
}

/** Renders its children only in the `realworld` profile. */
export function RealworldOnly({ children }: { children: ReactNode }) {
  return useIsRealworld() ? <>{children}</> : null;
}

/** Renders its children only in the `synthetic` profile. */
export function SyntheticOnly({ children }: { children: ReactNode }) {
  return useIsRealworld() ? null : <>{children}</>;
}
