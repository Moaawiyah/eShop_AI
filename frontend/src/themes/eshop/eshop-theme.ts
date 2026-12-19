import { defineTheme } from "@astryxdesign/core/theme";

/**
 * Astryx theme of the storefront. Every colour points at a token of `src/app/globals.css`, so the
 * brand and both colour modes stay defined in one place and follow the `.dark` class.
 *
 * Source file: after a change (or an Astryx upgrade) run `npm run build:theme`, which regenerates
 * `built/`. The app loads only the built files. The build warns that `--primary` and the other
 * app tokens are not Astryx tokens; that is expected, globals.css defines them.
 */
const FONT = "var(--font-geist-sans), ui-sans-serif, system-ui, sans-serif";

export const eshopTheme = defineTheme({
  name: "eshop",
  tokens: {
    "--color-accent": "var(--primary)",
    "--color-on-accent": "var(--primary-foreground)",
    "--color-text-primary": "var(--foreground)",
    "--color-text-secondary": "var(--muted-foreground)",
    "--color-text-accent": "var(--primary)",
    "--color-background-body": "var(--background)",
    "--color-background-surface": "var(--card)",
    "--color-background-card": "var(--card)",
    "--color-background-muted": "var(--muted)",
    "--color-background-blue": "var(--tint-blue)",
    "--color-background-purple": "var(--tint-purple)",
    "--color-background-cyan": "var(--tint-cyan)",
    "--color-background-pink": "var(--tint-pink)",
    "--color-background-green": "var(--tint-green)",
    "--color-background-teal": "var(--tint-teal)",
    "--color-background-orange": "var(--tint-orange)",
    "--color-background-yellow": "var(--tint-yellow)",
    "--color-neutral": "var(--secondary)",
    "--color-border": "var(--border)",
    "--color-border-emphasized": "var(--input)",
    "--font-family-body": FONT,
    "--font-family-heading": FONT,
    "--radius-element": "var(--radius)",
    "--radius-container": "calc(var(--radius) * 1.8)",
    "--text-display-1-size": "clamp(2.125rem, 1.5rem + 2.4vw, 3.25rem)",
    "--text-display-1-leading": "1.05",
    "--text-display-1-weight": "600",
    // Same scale as `text-title` in globals.css.
    "--text-display-2-size": "clamp(1.5rem, 1.2rem + 1.2vw, 2.25rem)",
    "--text-display-2-leading": "1.15",
    "--text-display-2-weight": "600",
    "--text-heading-2-size": "clamp(1.5rem, 1.2rem + 1.2vw, 2.25rem)",
    "--text-heading-2-leading": "1.15",
    "--text-body-size": "1rem",
    "--text-body-leading": "1.5",
    "--text-large-size": "1.125rem",
    "--text-large-leading": "1.55",
    "--text-large-weight": "400",
    "--text-supporting-size": "0.875rem",
    "--text-supporting-leading": "1.45",
  },
});
