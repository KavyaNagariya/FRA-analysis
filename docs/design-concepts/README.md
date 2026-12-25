# FRA Intelligence — Light-Mode Desktop Design Concepts (1440px)

Before/after visual reference pairs for decluttering the 5 core views while keeping the warm editorial identity in [`DESIGN.md`](../../DESIGN.md) (`#FAF8F5` linen canvas, `#FFFFFF` cards, `#E8E3DA` hairlines, `#1F1E1D` ink, `#CC785C` terracotta accent, `Newsreader` / `Source Sans 3` / `JetBrains Mono`) and aligning UI labels strictly to [`GLOSSARY.md`](../../GLOSSARY.md).

## Shared Decisions Locked In

- **Scope:** 5 core views — Landing (`/`), Workbench Standby (`/analysis`), Workbench Active Inspection (`/inspect/2`), Diagnostic Runs (`/history`), Standards (`/about`).
- **Theme & Viewport:** Light mode, Desktop `1440px` (`1440×900` live baseline captures; `16:9` flat redesign mockups).
- **Top Navigation (all pages):** Logo left · `Workbench` · `Diagnostic Runs` · `Standards` · theme toggle right. Removes the duplicate `Diagnostic Workbench` CTA button and replaces `Fleet Records` with `Diagnostic Runs` per [`GLOSSARY.md`](../../GLOSSARY.md). The diagnostic status pill moves out of the global header into the `/inspect/<id>` header.
- **Structural Decluttering:** Fewer nested borders, flatter hairline-separated surfaces, progressive disclosure for secondary options/simulators, and strict above-the-fold priority.

> **Docs Note:** `DESIGN.md` and `PRODUCT.md` were intentionally left unchanged for now.

---

## Redesign Variations Overview

Three cohesive directions were designed for the 5 core views:

| Variant | Aesthetic Direction | Status |
| --- | --- | --- |
| **Variant A — Editorial Calm** | Warm linen `#FAF8F5`, `#FFFFFF` hairline cards, centered 3-link top nav, `Newsreader` + `Source Sans 3` + `JetBrains Mono` | **5/5 complete** |
| **Variant B — Swiss Precision Instrument** | Alabaster `#F7F7F5`, sharp `4px` corners, hairline architectural grid, left-aligned geometric sans + tabular mono telemetry | **5/5 complete** |
| **Variant C — Left-Rail Warm Lab Studio** | Warm linen `#FAF8F5` + slim `#F3EFE7` left sidebar rail replacing the top nav for maximum vertical breathing room | **1/5 complete** *(image model quota reached `HTTP 429` after Landing; resets in ~4h41m)* |

---

## Side-by-Side Comparison

### 1. Landing (`/`)

| Live Baseline (`1440×900`) | Variant A — Editorial Calm |
| --- | --- |
| ![Landing baseline](01-landing-baseline.png) | ![Landing Variant A](01-landing-redesign.jpg) |

| Variant B — Swiss Precision | Variant C — Left-Rail Studio |
| --- | --- |
| ![Landing Variant B](01-landing-redesign-vB-swiss.jpg) | ![Landing Variant C](01-landing-redesign-vC-rail.jpg) |

**What changed (Variant A):**
- Cut 3 hero buttons down to 1 primary charcoal CTA (`Open Workbench`) and 1 quiet link (`View Diagnostic Runs →`).
- Removed the 6-card KPI wall + 2 wide metric strips above the diagram and trimmed the page from 7 stacked sections to 4: Hero → Isometric SFRA Anatomy Diagram → 4-number telemetry strip + preview curve → quiet footer CTA.
- Eliminated the redundant 3-pillar card row and moved the full fleet table exclusively to `/history`.

---

### 2. Workbench — Standby / Upload (`/analysis`)

| Live Baseline (`1440×900`) | Variant A — Editorial Calm | Variant B — Swiss Precision |
| --- | --- | --- |
| ![Workbench standby baseline](02-workbench-standby-baseline.png) | ![Workbench standby Variant A](02-workbench-standby-redesign.jpg) | ![Workbench standby Variant B](02-workbench-standby-redesign-vB-swiss.jpg) |

**What changed (Variant A):**
- Replaced the always-open bordered `Asset ID` + `Assign as Healthy Baseline` box inside the upload card with a single collapsed disclosure row (`▸ Optional: Asset ID & assign as Healthy Baseline`).
- Flattened the **Registered Transformer Assets** section into a clean 3-column hairline-divided row that now fits cleanly above the fold.

---

### 3. Workbench — Active Inspection (`/inspect/2` · `TX-400KV-GSU-02`)

| Live Baseline (`1440×900`) | Variant A — Editorial Calm | Variant B — Swiss Precision |
| --- | --- | --- |
| ![Workbench active baseline](03-workbench-active-baseline.png) | ![Workbench active Variant A](03-workbench-active-redesign.jpg) | ![Workbench active Variant B](03-workbench-active-redesign-vB-swiss.jpg) |

**What changed (Variant A):**
- Replaced the boxed asset header + separate 4-KPI card row with a single-line header (`TX-400KV-GSU-02`, `Run #2 · Compared to Healthy Baseline`, `Critical · High Severity` pill, `Upload New Sweep`, `Download PDF`).
- Kept a chart-first 2-column workspace (`Bode Magnitude Response` ~68% + single hairline-divided Diagnostic Summary rail ~32% — no nested inner cards).
- Brought all 3 flat **Diagnostic Sub-bands** columns (`LF < 2 kHz`, `MF 2–100 kHz`, `HF > 100 kHz`) cleanly above the fold with real Run #2 values (`CCF 0.8234 / 0.4228 / 1.0000`).

---

### 4. Diagnostic Runs (`/history`)

| Live Baseline (`1440×900`) | Variant A — Editorial Calm | Variant B — Swiss Precision |
| --- | --- | --- |
| ![Diagnostic Runs baseline](04-diagnostic-runs-baseline.png) | ![Diagnostic Runs Variant A](04-diagnostic-runs-redesign.jpg) | ![Diagnostic Runs Variant B](04-diagnostic-runs-redesign-vB-swiss.jpg) |

**What changed (Variant A):**
- Replaced the 8 bordered KPI cards (2×4 grid) and separate filter bar with **1 hairline-separated summary strip** (`28` Total Runs · `0.0789` Mean Global Correlation · `25.5 / 100` Mean Composite Score) and **status count-pills** integrated directly into the table card toolbar.
- Renamed page title & nav from `Fleet Records` to `Diagnostic Runs` per [`GLOSSARY.md`](../../GLOSSARY.md).
- Freed vertical space so 7 crisp tabular rows appear immediately above the fold.

---

### 5. Standards & Methodology (`/about`)

| Live Baseline (`1440×900`) | Variant A — Editorial Calm | Variant B — Swiss Precision |
| --- | --- | --- |
| ![Standards baseline](05-standards-baseline.png) | ![Standards Variant A](05-standards-redesign.jpg) | ![Standards Variant B](05-standards-redesign-vB-swiss.jpg) |

**What changed (Variant A):**
- Replaced the pill badge wall and horizontal sticky pill nav (which overlaps scrolled headings in the live app) with a journal-style **2-column reading layout**: slim sticky left TOC (`ON THIS PAGE`) + borderless hairline-separated editorial column.
- Flattened **Diagnostic Sub-bands** into an open 3-column typographic strip and collapsed the **Interactive Sub-band Response Simulator** into a clean bottom disclosure row.

---

## Known Mockup Artifacts (Adjust During Implementation)

- **Landing (`01-landing-redesign.jpg`):** Footer copyright reads `© 2024`; update when implementing.
- **Diagnostic Runs (`04-diagnostic-runs-redesign.jpg` & `-vB-swiss.jpg`):** Summary strip (`28`, `0.0789`, `25.5`) and rows `#1`–`#2` use live `data/fra_diagnostics.db` metrics; rows `#3`–`#8` show illustrative values in the mockups.
- **Standards (`05-standards-redesign.jpg`):** The Variant A generated RLC ladder schematic omits an explicit `L_core` label (present in **Variant B** `05-standards-redesign-vB-swiss.jpg`); keep `L_core` in the implemented SVG.
- **Live baseline capture notes:** `fullPage` capture is unsupported in the built-in browser view, so baseline PNGs show the primary `1440×900` top viewport for each route (captured from `http://127.0.0.1:5055` with `data-theme="light"`).
