---
Status: accepted
---

# Store Sweeps and Diagnostic Runs in a Relational Database with On-Demand PDFs

Fleet records were previously hardcoded in `app/app.py` (`FLEET_RECORDS`), uploaded CSVs were saved directly to `data/` with unsanitized filenames, and every analysis overwrote a single shared `reports/report.pdf`. We are moving to SQLAlchemy backed by SQLite locally and PostgreSQL-ready via `DATABASE_URL`, separating **Transformer Asset**, **Sweep** (including raw frequency, magnitude, and optional phase arrays), and **Diagnostic Run** (immutable analysis results), and generating PDF reports on demand at `/reports/<run_id>.pdf`.

## Considered Options

- **Filesystem uploads + DB metadata only**: Keeps database rows smaller, but breaks on ephemeral web-host disks and keeps filename-collision and path-traversal risks.
- **Flat JSON/CSV files**: Zero database driver dependency, but fragile under concurrent writes and awkward for relational queries between assets, baselines, and runs.
- **Database-backed Sweeps + on-demand PDFs (chosen)**: Keeps application state stateless and portable across local SQLite and future managed Postgres hosting, with honest error handling instead of fabricated fallback curves.

## Consequences

- Database size grows with stored sweep arrays (acceptable for typical 200–1,000 point SFRA curves).
- `reports/report.pdf` is no longer overwritten as global mutable state; PDF downloads are scoped to a specific Diagnostic Run ID.
- The `data/` directory is reserved for canonical reference/sample fixtures rather than runtime user uploads.
