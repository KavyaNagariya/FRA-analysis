# FRA Domain Glossary & Ubiquitous Language

Authoritative domain glossary and ubiquitous language for the repository (expanding on the foundational concepts in [CONTEXT.md](CONTEXT.md)).

## Core Concepts

### Sweep Frequency Response Analysis (SFRA / FRA)
A non-destructive diagnostic method used to evaluate the mechanical and electrical integrity of power transformers by injecting a low-voltage sinusoidal signal across a wide frequency range (typically 20 Hz to 2 MHz) and measuring the transferred response.

### Healthy Baseline
A reference frequency response signature assigned to a specific **Transformer Asset** representing its known healthy condition (e.g., at factory commissioning, prior to transport, or post-refurbishment). When an asset has no assigned Healthy Baseline, comparisons fall back to the **Canonical Reference Sweep**.

### Canonical Reference Sweep
The repository-shipped, valid 500-point (20 Hz–1 MHz) healthy curve at `data/fra_healthy.csv`, seeded into the database as an immutable system-default baseline `Sweep` (`is_system_default=True`, `is_baseline=True`). Used as the read-only fallback comparison curve whenever a **Transformer Asset** has no assigned **Healthy Baseline**. Distinct from a transformer's own uploaded **Healthy Baseline** and from other valid **Canonical Sample Curves**.
_Avoid_: healthy reference curve, default CSV, golden file (when referring to the seeded healthy fallback)

### Canonical Sample Curve
A valid repository-shipped sample file in `data/` used for seeding and tests (e.g., 500-point `data/fra_faulty.csv`, `data/FRA_Mock_Data_001.csv`, `data/FRA_Mock_Data_Large.csv`). Not used as the fallback **Canonical Reference Sweep**.

### Diagnostic Sub-bands (IEEE Std C57.149 / IEC 60076-18)
Standardized frequency regions associated with specific internal transformer components:
- **Low Frequency Band (LF, < 2 kHz)**: Governed primarily by main core magnetizing inductance and magnetic circuit geometry. Deviations indicate core displacement or core grounding anomalies.
- **Medium Frequency Band (MF, 2 kHz – 100 kHz)**: Governed by winding inductance and inter-winding/ground capacitance. Deviations indicate axial/radial winding deformations or coil shifts.
- **High Frequency Band (HF, > 100 kHz)**: Governed by winding terminal leads, tap changers, and measurement setup/grounding impedances. Deviations reflect loose leads or measurement artifacts. *(Note: `src/analyzer.py` currently emits the legacy `per_band` dict key `"High (Insulation)"` for backwards compatibility; `src/report.py` renders canonical `High Frequency (HF)` labels.)*
_Avoid_: frequency band, per-band (prefer Diagnostic Sub-band)

## Fault Classifications

### Winding Deformation
Mechanical distortion, axial collapse, radial bucking, or physical displacement of the winding coils caused by electromagnetic forces during short-circuit faults or mechanical transit shocks.

### Core Displacement
Movement, shifting, or unintended multiple grounds of the transformer laminated core assembly, typically manifesting as significant shifts in the low-frequency inductive resonance peaks.

### Insulation Degradation
Aging, moisture ingress, or dielectric deterioration of transformer paper and oil insulation, causing permittivity changes and subtle capacitance variations across mid-to-high frequency bands.

### Loose Connection
High contact resistance or loose contact in winding terminations, tap leads, or bushings, introducing damping and deviations in characteristic resonance troughs. *(Defined in the domain glossary for future coverage; not yet predicted by the 4-class ML classifier.)*

## Diagnostic Metrics & Statuses

### Sub-band Correlation Coefficient (CCF / $R^2$ / $\rho$)
Statistical cross-correlation between baseline and test magnitude vectors computed separately within a single **Diagnostic Sub-band** to pinpoint localized structural anomalies. Distinct from **Global Correlation**, which spans the entire valid sweep intersection.

### Global Correlation
Overall Pearson cross-correlation coefficient ($r$) between baseline and test magnitude vectors across all overlapping frequency grid points (`global_correlation` in DB; legacy key `"correlation"` in `src/analyzer.py`). *(Note: some UI templates abbreviate correlation display as `R²`; do not conflate Global Correlation with per-band **Sub-band Correlation Coefficient**.)*

### Maximum Magnitude Deviation ($\Delta \text{dB}$)
The peak absolute decibel difference between baseline and test signals across the frequency sweep or within an individual Diagnostic Sub-band (`max_dev_db` in DB).
_Note on legacy drift_: `src/analyzer.py` currently returns this value under the dict key `"shift"`. Do not conflate it with **Resonance Peak Frequency Shift ($\Delta f$)**.

### Resonance Peak Frequency Shift ($\Delta f$)
The shift in frequency location of characteristic resonance peaks and anti-resonance zeros resulting from changes in internal $L$ and $C$ parameters.

### Composite Score
The bounded 0–100 blended diagnostic score combining worst valid Sub-band Correlation Coefficient (60%) and ML confidence (40%), persisted as `composite_score`.
_Avoid_: health score, health/composite score, Health Index, Health Integrity Score

### Diagnostic Status vs. Severity Level
- **Diagnostic Status** (ordered worst-to-best for multi-sweep ranking): `Critical` (3) > `Danger` (2) > `Warning` (1) > `Healthy` (0) > `Insufficient Data` (-1).
- **Severity Level** (display label mapped from status): `High` (`Critical`/`Danger`), `Medium` (`Warning`), `Low` (`Healthy`), `Unknown` (`Insufficient Data`).

## Ingestion, Validation & Fixtures

### Hard Error
A fatal validation failure (`ValidationError`, a `ValueError` subclass) that rejects an upload with HTTP 400 and persists nothing (e.g., unsupported extension, file > 10 MB, empty/unreadable file, missing frequency/magnitude columns, zero valid numeric rows, zero valid sweeps, or `is_baseline` set on a multi-sweep upload).

### Soft Warning
A non-fatal diagnostic quality notice (`{"code": "<snake_case>", "message": "<text>"}`) allowing analysis to proceed across two persistence scopes:
- **Sweep-intrinsic (`Sweep.warnings`)**: `sparse_sweep` (`2 <= native_point_count < 12`), `smoothing_skipped` (`native_point_count <= 11`), `linear_interpolation_fallback` (`2 <= native_point_count < 4`).
- **Run-level (`DiagnosticRun.warnings`)**: the test sweep's `Sweep.warnings` plus `partial_subband_coverage` (triggered when **1 or more** Diagnostic Sub-bands, including all 3, return `Insufficient Data`) and any `invalid_sweep_skipped` warnings (triggered when a group in a **Multi-Sweep Upload** has zero valid numeric rows or `< 2` distinct valid points post-dedup). Excludes baseline sweep preprocessing warnings.

### Invalid Sweep
A sweep group containing zero valid numeric rows or fewer than 2 distinct valid frequency-magnitude points (evaluated after dropping duplicate frequencies). Rejected as a **Hard Error** (HTTP 400) if it is the only sweep or if no valid sweeps remain; otherwise skipped with an `invalid_sweep_skipped` **Soft Warning** inside a **Multi-Sweep Upload**.

### Sparse Sweep
A valid **Sweep** with `2 <= points < 12` valid numeric points. Analysis proceeds with Soft Warnings (`sparse_sweep`, `smoothing_skipped`, and `linear_interpolation_fallback` when `< 4` points), distinct from an **Invalid Sweep**.

### Multi-Sweep Upload
A single CSV/XLSX upload containing multiple **Sweeps** grouped by metadata columns (such as `Transformer_ID` / `Asset_ID`), as distinct from a single-sweep upload containing exactly one sweep group. Valid sweeps are persisted individually; **Invalid Sweeps** are skipped with `invalid_sweep_skipped` warnings unless zero valid sweeps remain (HTTP 400).
_Avoid_: batch, batch file (when referring to multiple sweeps)

### Test Fixture
An intentionally malformed, empty, sparse, or non-FRA file stored strictly under `tests/fixtures/` for automated validation tests—never kept inside `data/`.

## Asset & Diagnostic Records

### Transformer Asset
A physical power transformer tracked in the fleet registry (identified by unique `asset_id`, mapped from metadata aliases `Transformer_ID` / `Asset_ID`, optional substation/voltage/power rating), optionally linked to its assigned **Healthy Baseline** Sweep. Multi-sweep uploads lacking an asset ID metadata value fall back to the reserved `asset_id` `"UNASSIGNED"`.
_Avoid_: Fleet record (when referring to the transformer itself), device, unit, transformer ID (when referring to the entity)

### Sweep
A single ordered frequency-magnitude (and optionally phase-angle measurement, e.g., `Phase_deg` / `Phase_rad` — distinct from transformer winding phase metadata like `Phase_ID` / `Phase_A`) curve captured during one test on a specific transformer winding and date. Every upload inserts a new `Sweep` row storing **Native Uploaded Arrays** (retained post-dedup rows in raw upload order) as JSON in the database.
_Avoid_: Dataset, upload, row (when referring to a curve)

### Native Uploaded Array vs. Common Grid
- **Native Uploaded Array (`raw_sweep`)**: the post-dedup frequency, magnitude, and optional phase-angle vectors in raw upload order, persisted inside `sweeps`.
- **Common Grid**: the standardized 500-point log-spaced 20 Hz–1 MHz interpolation grid computed by `preprocess_sweep()` for diagnostic scoring and aligned chart/PDF rendering.

### Diagnostic Run
An immutable record of one executed comparison between a test **Sweep** and a baseline **Sweep** (**Healthy Baseline** or **Canonical Reference Sweep**), capturing Diagnostic Sub-band metrics, fault classification, Composite Score, Diagnostic Status, Severity Level, Soft Warnings, timestamp, and recommended action.
_Avoid_: Fleet record (when referring to a test result), history entry, scan log

### SFRA Diagnostic Report
A 2-page A4 PDF audit document generated on demand for a single **Diagnostic Run** (`/reports/<run_id>.pdf`), presenting asset and baseline provenance, spectral plots, **Diagnostic Sub-band** metrics, **Soft Warnings**, **Diagnostic Status**-keyed recommendations, standards thresholds, and field review sign-off.
_Avoid_: FRA Diagnostic Analysis Report, health report, fleet report (when referring to a single-run PDF)
