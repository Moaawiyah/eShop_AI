# ADR-0015: Recharts for Admin Dashboard Charts

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-11 |
| Deciders | Project owner (approval pending) |
| Jira | SHOP-045 |

## Context

The admin dashboard (FR-ADM-012) shows a small chart of revenue per day, and
SHOP-050 later adds trends and category charts. ROADMAP M4 requires a frontend charting
library selected in SHOP-045. Requirements: free licence (MIT, ISC or Apache), React 19 and
Next.js App Router compatibility, theming through the existing design tokens in light and
dark, an accessible text alternative, and no impact on the storefront bundle.

## Decision

Use **Recharts 3** (MIT), following the shadcn/ui chart pattern: a thin wrapper maps tokens
(`var(--primary)`, `var(--muted-foreground)`, `var(--border)`) to chart colours.

- Charts are client components loaded with `next/dynamic` inside the admin route group only, so
  the storefront never downloads the library.
- Every chart has a text alternative: a visually hidden data table with the same figures, and
  an `aria-label` summary on the figure. The chart itself is `aria-hidden` for the SVG details.
- Colours come from tokens only; no hardcoded values.

## Alternatives Considered

| Alternative | Size and fit | Reason not chosen |
|---|---|---|
| visx (MIT) | Modular primitives, smallest for one bar chart (tens of kB gzipped) | Low-level: axes, tooltips, responsiveness and keyboard behaviour are assembled by hand, which costs more code for SHOP-050's extra charts |
| uPlot (MIT) | About 15 kB gzipped, canvas | Imperative, not React-native; canvas output has no accessible DOM; theming needs manual redraws |
| Hand-written SVG | Zero dependency | Fine for one bar series, but every later chart repeats axes, scaling and tooltip code |
| Chart.js (MIT) | About 70 kB gzipped plus a React wrapper | Canvas: no accessible DOM and CSS-token theming needs JS |

## Consequences

**Positive**

- Declarative React API; SVG output themed by CSS variables, so light and dark follow the theme.
- Shared by SHOP-050 (trends, category charts); widely used and maintained; React 19 supported.

**Negative**

- The heaviest option (roughly 90 to 100 kB gzipped, limited tree-shaking) and a new dependency
  with transitive packages. Mitigated by lazy loading in the admin only.
- Swapping later (for example to visx) means rewriting the one thin chart wrapper, not the pages.

## Related Requirements and Tasks

- Requirements: FR-ADM-012 (dashboard), FR-ADM-013 (trends, SHOP-050)
- Tasks: SHOP-045; reused by SHOP-050
- Documents: `docs/ROADMAP.md` section 7 (M4 technologies); `docs/ARCHITECTURE.md` section 8.1

## Reconsideration Conditions

- The admin bundle budget is exceeded or Recharts stops supporting the React version in use:
  move to visx or hand-written SVG.
- A chart needs more than a few thousand points: consider a canvas library such as uPlot.
- A licence or maintenance change makes Recharts unsuitable.
