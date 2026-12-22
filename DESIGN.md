# Twiggy Genie Design System

## Direction
A calm, warm, editorial Indian food-tech companion paired with transparent AI execution. Inspired by contemporary dining platforms and focused AI workspaces — never generic SaaS card grids or purple AI gradients.

## Color Tokens (`frontend/src/index.css`)
- **Canvas & Surfaces:**
  - `--bg: #f8f5f0` (warm ivory)
  - `--bg-subtle: #f1ece3` (sidebar & right cart rail)
  - `--surface: #ffffff` (central chat & explore workspace)
  - `--surface-warm: #fcfaf7` (inputs, callouts, quiet cards)
- **Ink & Borders:**
  - `--ink: #1a1614` (espresso primary text)
  - `--ink-soft: #433d39` (secondary prose)
  - `--muted: #5c5550` (captions, WCAG AA >6:1)
  - `--border: #e6ddd1`, `--border-strong: #d4c8b8`
- **Brand & Status:**
  - `--accent: #d94f1c` (saffron terracotta), `--accent-hover: #b83f12`, `--accent-soft: #fff1eb`
  - `--ok: #146c3e` (cardamom green / veg safe)
  - `--warn: #a34d06` (egg / expiring soon / preparing)
  - `--err: #b42318` (allergen / closed / high-value confirm)
  - `--info: #1d4ed8` (safety filter notes / placed status)

## Typography
- Self-hosted `@fontsource/plus-jakarta-sans` (`500`, `600`, `700`, `800`) for display headings, wordmark, and hero titles (`-0.035em` tracking).
- Self-hosted `@fontsource/inter` (`400`, `500`, `600`, `700`) for chat prose, tables, forms, and UI labels.
- `font-variant-numeric: tabular-nums` scoped strictly to `₹` totals, countdowns, ratings, quantities, and ETAs.

## Layout Architecture
- **Auth screen:** split editorial showcase (`auth-showcase` dark espresso panel + clean underline-tabbed form pane).
- **Authenticated desktop (≥1120px):** 3-column full-height shell — `248px` left navigation sidebar · fluid central workspace (`chat`, `explore`, `orders`, `preferences`) · `340px` live cart & order preview rail.
- **Tablet / Mobile:** collapsible navigation drawer, slide-over cart drawer, and sticky bottom cart summary bar.

## Key Safety UI Patterns
- **FSSAI-style accessible marks (`DietMark.tsx`):** inline SVG square-dot (`veg`, `egg`) and square-triangle (`nonveg`) icons with `role="img"` and `aria-label`.
- **Collapsible Activity Timeline (`ChatPanel.tsx`):** plain-language agent steps with expandable raw tool arguments/results and explicit refusal labels (`Blocked · safety rule`, `Blocked · kitchen closed`, `Blocked · over budget`).
- **Elevation reserved for focus:** flat hairline separation across workspace; shadows only on `OrderPreview` and slide-over drawers.
- **High-value double confirmation (> ₹2,000):** explicit review checkbox before unlocking the final confirmation button.
