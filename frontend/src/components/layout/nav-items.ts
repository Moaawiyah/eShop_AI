export type NavItem = {
  label: string;
  href: string;
  /** Public feature flag that must be on for the item to be shown. */
  requiresAssistant?: boolean;
};

/** Primary navigation. Feature-flagged items are hidden while their flag is off. */
export const NAV_ITEMS: readonly NavItem[] = [
  { label: "Home", href: "/" },
  { label: "AI assistant", href: "/assistant", requiresAssistant: true },
  { label: "System status", href: "/status" },
];

/** The items to show for the current public flags. */
export function visibleNavItems(assistantEnabled: boolean): readonly NavItem[] {
  return NAV_ITEMS.filter(
    (item) => !item.requiresAssistant || assistantEnabled,
  );
}
