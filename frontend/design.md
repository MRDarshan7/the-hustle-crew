# Landtitle AI — Frontend Design System

## Design Philosophy
A warm, tactile, paper-like "digital living room" aesthetic adapted into a calm, high-clarity **desktop-first land-record workbench**. Entangled land records feel intimidating to families; the interface softens dense legal artifacts with warm neutrals, gentle elevation, and plain-language bilingual framing while keeping legal risk signals, Tamil text, and scanned documents crisp and unmistakable.

## Color Palette

### Core Surfaces & Ink
- **Primary Canvas:** `#FDFCF8` (warm off-white paper)
- **Elevated Card Surface:** `#FFFFFF`
- **Muted / Input Surface:** `#F6F4EE` (subtle warm stone tint for tables, PDF backdrops, and inputs)
- **Primary Text:** `#292524` (soft charcoal — headings, body, active buttons, dark pill CTAs)
- **Muted Text:** `#78716C` (metadata, timestamps, secondary labels)
- **Subtle Border:** `#E7E5E4` (1px hairline dividers on cards, tables, and accordions)

### Soft Brand Accents
- **Peach / Coral (Primary Accent):** `#FFB7B2` (primary pill CTA, dot mark, active highlights — **always pair with `#292524` dark text**, never white text)
- **Sage Wash (Verified / Ready / Clean):** `#E8EFE8` background with `#1F5132` text/icons
- **Lavender Wash (Lineage / Authority / Drafts):** `#EFEDF4` background with `#433878` text/icons
- **Hero Ambient Blobs:** `#FFE4E1` and `#E6E6FA` at `55%–60%` opacity with heavy blur (`blur-3xl`)

### Semantic Legal-Risk Status Tokens (High Contrast)
- **Ready / Resolved / Registered Transfer:** bg `#E8EFE8`, border `#C5DAC5`, text `#1F5132`
- **Action Needed / Absent Co-Heir / Pending Mutation:** bg `#FEF3C7`, border `#FCD34D`, text `#92400E`
- **Blocked / Critical / Rival Court Matter:** bg `#FEE2E2`, border `#FCA5A5`, text `#991B1B`
- **Revenue Authority / Neutral Info / GPA:** bg `#EFEDF4`, border `#D4CEE6`, text `#433878`

## Typography
Load Google Fonts: **Outfit**, **Noto Sans Tamil**, and **Reenie Beanie**.

- **Primary UI & Headings:** `'Outfit', 'Noto Sans Tamil', sans-serif`
  - **Hero Title:** `48px–72px` responsive, sentence-case only, `tracking-tight` (`-0.025em`), `font-semibold` (`600`).
  - **Section Titles:** `24px–32px`, sentence-case, `font-medium` (`500`).
  - **Body & Table Text:** `14px–15px` (`line-height: 1.55` for English; **`1.65–1.75`** when Tamil text is present so ascenders, vowel signs, and pulli dots never clip).
  - **Numeric Codes / Survey Numbers / Extents:** `tabular-nums` (`font-variant-numeric: tabular-nums`) so register columns align cleanly.
- **Expressive Accent (Strict Restraint):** `'Reenie Beanie', cursive`
  - Allowed **only** on at most one emphasised word in the hero headline and subtle informal-note signatures (preceded by a `32px` hairline rule, `24px` `#78716C`).
  - **Never** use cursive for survey numbers, acreages, dates, legal warnings, buttons, navigation, or table cells.

## Texture, Radius & Elevation
- **Paper Grain Overlay:** Fixed full-viewport `div` (`inset: 0`, `z-index: 50`, `pointer-events: none`, `mix-blend-mode: overlay`) using an inline SVG `feTurbulence` filter (`baseFrequency="0.65"`). Set opacity to **`0.15`** (softened so scanned Tamil deeds, FMB lines, and dense comparison tables stay legible).
- **Border Radii:**
  - Pills, buttons, nav bar, status badges: `9999px` (`rounded-full`)
  - Hero panels & Case Picker cards: `24px` (`rounded-3xl`)
  - Feature cards & drawers: `20px–32px`
  - Workspace tables, React Flow nodes, document viewer panes, and accordions: `16px` (`rounded-2xl`)
- **Soft Shadows:** `0 4px 20px -2px rgba(0, 0, 0, 0.05)` for floating cards; `0 8px 30px -4px rgba(0, 0, 0, 0.07)` for the floating pill nav bar and modals.

## Motion
- **Hero Ambient Blobs:** `6s` gentle vertical float (`translateY` `±10px`, `ease-in-out`, infinite).
- **Landing Reveal-on-Scroll:** `translateY(24px → 0)` + `opacity(0 → 1)`, `0.7s ease-out`.
- **Workspace View Transitions & Tabs:** Fast `150ms–220ms` ease-out (keep functional tools snappy, never sluggish).
- **Accordions (Glossary, Discrepancy Cure Drawers, Legal Notes):** Smooth height/grid transition (`400ms–500ms ease-in-out`) with `+` icon rotating `45°` when expanded.
- **Physical Note Touch:** Optional `±0.6°` slight rotation solely on informal family-note/koorchit summary callouts. Keep tables, comparison matrices, graphs, and forms completely level.

## Component Patterns & Layout
- **Floating Pill Navigation Bar:** Sticky/fixed centered pill (`max-w-5xl`, `bg-white/70`, `backdrop-blur-[20px]`, `rounded-full`, soft shadow). Left: small circular `#FFB7B2` mark with centered white dot + `Landtitle AI` wordmark. Center: `14px` Outfit Medium tabs (`Cases`, `Document Locker`, `Lineage & Matrix`, `Cure & Readiness`). Right: `#292524` dark pill CTA **`Upload Docs`**.
- **Case Picker Cards (Horizontal Scroll Strip):** `288px × 160px` white `rounded-3xl` cards with soft shadow, top-left muted jurisdiction/doc-count label (`13px`), bottom title (`19px` `#292524`), neutral bundle labels only, and subtle pastel accent border/title shift on hover.
- **Desktop-First Workbench (`1280px–1440px` target):** Clean top case-context bar when a case is open (neutral case name, 4-holder badge, `Fast cached` / `Live run` indicator, overall readiness pill), generous side-by-side split panes, and graceful stacked fallback below `1024px`.
- **Do Not Include:** Breathing animations, mobile phone mockup stacks, diary testimonial grids, or email waitlist forms.