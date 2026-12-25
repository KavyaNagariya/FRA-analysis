---
Status: accepted
---

# Generate Diagnostic PDF Reports with ReportLab and Matplotlib

Our web workbench uses Jinja2, Tailwind CSS, and Chart.js, so rendering PDFs via HTML/CSS would share templates and styling directly. Instead, we are keeping `reportlab` and `matplotlib` (with `plt.style.context` isolation and high-DPI light-theme output) for the redesigned A4 **Diagnostic Run** PDF streamed on demand at `/reports/<run_id>.pdf`.

## Considered Options

- **HTML/CSS → PDF (WeasyPrint or headless Chromium/Playwright)**: Reuses web CSS and typography directly, but introduces native system libraries (Cairo/Pango/GTK on Windows) or a large headless browser binary on deployment hosts, plus slower per-request startup.
- **ReportLab + Matplotlib (chosen)**: Zero new native/system dependencies across Windows and Linux/EC2, sub-second in-memory `io.BytesIO` streaming, and direct control over exact A4 pagination, Swiss hairline layout, and high-DPI scientific Bode plots.

## Consequences

- Typography and layout must be maintained separately from web CSS (using bundled/registered TTF fonts or explicit fallback stacks in `src/report.py`).
- Matplotlib plots embedded in PDFs must always render under an isolated light-theme context (`plt.style.context`) so web/pipeline dark-mode plots cannot leak global `rcParams`.
- Vector/CSS changes in `app/static/css/theme.css` do not automatically propagate to PDF output and must be updated deliberately in `src/report.py`.
