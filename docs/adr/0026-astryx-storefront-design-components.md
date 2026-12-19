# ADR-0026: Astryx Components for the Storefront Design

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-19 |
| Deciders | Project owner |
| Jira | SHOP-127 |

The project owner asked for a storefront design with Astryx on 2026-12-18 and ordered its
integration on 2026-12-19. The status stays Proposed until the owner accepts this record.

## Context

The storefront used shadcn/ui (CLAUDE.md section 4) with one neutral card style for every product and
department. The redesign needs coloured surfaces and a heading and text scale that stay consistent on
the home, listing and product pages, in light and dark mode. Constraints: accessibility (NFR-ACC), the
page speed budgets (NFR-PERF-005 and 006), the Content Security Policy, and no styling runtime on
every page.

## Decision

Use three **Astryx** components (MIT, by Meta), `Card`, `Heading` and `Text`, on the **storefront pages
only**, beside shadcn/ui. shadcn/ui stays the library for controls, forms, dialogs and the back office.

- **Colours and fonts stay ours.** `src/themes/eshop/eshop-theme.ts` points every Astryx token at a
  token of `globals.css`, so the brand and both colour modes are still defined in one place.
- **Only the needed CSS is shipped.** `npm run build:theme` extracts the rules of the three components
  from Astryx's stylesheet. The result is committed in `src/themes/eshop/built/`. A unit test fails when
  a class the storefront renders has no rule, for example after an upgrade without a rebuild.
- **No theme runtime.** A `data-astryx-theme` attribute and the stylesheets replace Astryx's `Theme`
  component.
- **Layers:** the Astryx layers rank below Tailwind's utilities, so utility classes keep winning.
- A further Astryx component needs a reason: shadcn/ui has no equivalent, or the page speed stays in budget.

Two files of the product switcher (`src/components/hairline/`) are copied from Hairline UI (MIT) in the
shadcn/ui way. They are our source code, not a dependency, and their registry is not configured in
`components.json` because it serves unversioned code.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Tailwind classes on shadcn/ui cards | No new dependency, and possible. The owner chose Astryx for its ready-made type scale and surface variants |
| Astryx for the whole application | Replaces tested forms, dialogs and the back office without a benefit for the user |
| Astryx's complete stylesheet | 341 KB for 179 components; the subset is 60 KB (11 KB compressed) |
| Astryx's `Theme` component | Adds a runtime to every page for colours that CSS variables already provide |

## Consequences

**Positive**

- One surface and type scale on every storefront page; a new department needs one line and one tint.
- The back office does not load any Astryx CSS.

**Negative**

- Two component libraries. The boundary above keeps their use predictable.
- Four direct packages: `@astryxdesign/core` and its required `@stylexjs/stylex` at run time,
  `@astryxdesign/cli` and `postcss` for the build step. `package-lock.json` grows by 79 entries, most
  of them development-only. All licences are permissive, and `npm audit` reports no vulnerability.
- `@astryxdesign/core` and `@astryxdesign/cli` run an install script. Reviewed in version 0.7.29: it only
  prints a setup hint, without network access or file changes. Do not run the `astryx init` it
  suggests: that command writes to `AGENTS.md`. Review the script again when upgrading.
- Measured on 2026-12-19 (PE-1, mobile profile, median of three): LCP 1.36 s on the home page, 2.39 s
  on a listing and 1.14 s on a product page, against 0.93, 2.16 and 0.93 s before. The limit is
  2.5 s, so the listing page has little room left. INP is 80 ms on all three pages (limit 200 ms).
- Astryx is young (version 0.x), so an upgrade can rename classes. Rebuild the theme with every upgrade.

## Related Requirements and Tasks

- Requirements: NFR-ACC, NFR-PERF-005, NFR-PERF-006
- Tasks: SHOP-127; builds on SHOP-126
- Documents: `docs/ARCHITECTURE.md` section 6.3, `docs/DEVELOPMENT.md`

## Reconsideration Conditions

- A storefront page misses its page speed budget because of the Astryx CSS.
- An Astryx upgrade needs more than a theme rebuild, or the project is no longer maintained.
- A third component library is proposed: choose one library instead.
