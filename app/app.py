import io
import os
import re
import sys
import threading
from pathlib import Path

import pandas as pd
from flask import Flask, render_template, request, send_file
from sqlalchemy import select
from sqlalchemy.orm import joinedload
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

# Add the root directory to sys.path
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BASE_DIR not in sys.path:
    sys.path.append(BASE_DIR)

from src.data_loader import (
    ALLOWED_EXTENSIONS,
    MAX_UPLOAD_BYTES,
    ValidationError,
    load_fra_data,
)
from src.db import (
    DiagnosticRun,
    Sweep,
    TransformerAsset,
    align_diagnostic_run,
    create_db_engine,
    create_session_factory,
    get_canonical_reference_sweep,
    get_default_database_url,
    init_db,
    seed_database,
)
from src.pipeline import run_pipeline
from src.preprocessor import preprocess_sweep
from src.report import generate_report

TRUTHY_FORM_VALUES = {"1", "true", "on", "yes"}
_META_ASSET_ID_KEYS = ("transformer_id", "transformerid", "asset_id", "assetid")
_META_WINDING_KEYS = ("winding_type", "winding")
_META_DATE_KEYS = ("test_date", "date")

STATUS_RANK = {
    "Critical": 3,
    "Danger": 2,
    "Warning": 1,
    "Healthy": 0,
    "Insufficient Data": -1,
}

STATUS_STYLES = {
    "Healthy": {
        "badge": "bg-sage-tint text-sage border-sage-border",
        "dot": "bg-sage",
        "text": "text-sage",
        "bar": "bg-sage",
        "card_hover": "hover:border-sage-border hover:bg-sage-tint/30",
    },
    "Warning": {
        "badge": "bg-ochre-tint text-ochre border-ochre-border",
        "dot": "bg-ochre",
        "text": "text-ochre",
        "bar": "bg-ochre",
        "card_hover": "hover:border-ochre-border hover:bg-ochre-tint/30",
    },
    "Danger": {
        "badge": "bg-terracotta-tint text-terracotta border-terracotta-border",
        "dot": "bg-terracotta",
        "text": "text-terracotta",
        "bar": "bg-terracotta",
        "card_hover": "hover:border-terracotta-border hover:bg-terracotta-tint/30",
    },
    "Critical": {
        "badge": "bg-crimson-tint text-crimson border-crimson-border",
        "dot": "bg-crimson",
        "text": "text-crimson",
        "bar": "bg-crimson",
        "card_hover": "hover:border-crimson-border hover:bg-crimson-tint/30",
    },
    "Insufficient Data": {
        "badge": "bg-canvas-subtle text-ink-secondary border-border-medium",
        "dot": "bg-ink-muted",
        "text": "text-ink-secondary",
        "bar": "bg-ink-muted",
        "card_hover": "hover:border-border-medium hover:bg-canvas-subtle/50",
    },
}

DEFAULT_STATUS_STYLE = STATUS_STYLES["Insufficient Data"]
_INT_ID_RE = re.compile(r"^[0-9]+$")


def get_status_style(status):
    """Returns explicit style classes for all 5 Diagnostic Statuses with a neutral fallback."""
    if not status:
        return DEFAULT_STATUS_STYLE
    return STATUS_STYLES.get(status, DEFAULT_STATUS_STYLE)


def get_ccf_text_class(value, status=None):
    """Returns text color class matching the 4-tier CCF thresholds (neutral for Insufficient Data)."""
    if status == "Insufficient Data" or value is None:
        return "text-ink-muted"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "text-ink-muted"
    if v >= 0.98:
        return "text-sage"
    if v >= 0.90:
        return "text-ochre"
    if v >= 0.80:
        return "text-terracotta"
    return "text-crimson"


def format_frequency(value):
    """Formats a frequency in Hz into a readable label."""
    if value is None:
        return "—"
    try:
        freq = float(value)
    except (TypeError, ValueError):
        return "—"
    if freq >= 1_000_000:
        text = f"{freq / 1_000_000:.2f}".rstrip("0").rstrip(".")
        return f"{text} MHz"
    if freq >= 1_000:
        text = f"{freq / 1_000:.1f}".rstrip("0").rstrip(".")
        return f"{text} kHz"
    return f"{freq:.0f} Hz"


def worst_subband_label(per_band):
    """Derives the sub-band label from the worst valid entry in per_band, or '—'."""
    if not isinstance(per_band, dict):
        return "—"

    valid_entries = []
    for name, entry in per_band.items():
        if not isinstance(entry, dict):
            continue
        status = entry.get("status")
        ccf = entry.get("ccf")
        if status == "Insufficient Data" or ccf is None:
            continue
        try:
            ccf_val = float(ccf)
        except (TypeError, ValueError):
            continue
        valid_entries.append((STATUS_RANK.get(status, -1), -ccf_val, name, entry.get("range")))

    if not valid_entries:
        return "—"

    _, _, worst_name, worst_range = max(valid_entries, key=lambda item: (item[0], item[1]))
    if worst_range:
        return f"{worst_name} ({worst_range})"
    return worst_name


def compute_fleet_stats(records):
    """Computes high-level fleet telemetry summary metrics from DB-backed records."""
    total = len(records)
    healthy = sum(1 for r in records if (r.get("status") or "").lower() == "healthy")
    warning = sum(1 for r in records if (r.get("status") or "").lower() == "warning")
    danger = sum(1 for r in records if (r.get("status") or "").lower() == "danger")
    critical = sum(1 for r in records if (r.get("status") or "").lower() == "critical")
    insufficient_data = sum(
        1 for r in records if (r.get("status") or "").lower() == "insufficient data"
    )

    corr_vals = [r["corr"] for r in records if r.get("corr") is not None]
    score_vals = [r["composite_score"] for r in records if r.get("composite_score") is not None]

    mean_corr = round(sum(corr_vals) / len(corr_vals), 4) if (total > 0 and corr_vals) else None
    mean_composite_score = (
        round(sum(score_vals) / len(score_vals), 1) if (total > 0 and score_vals) else None
    )

    return {
        "total": total,
        "healthy": healthy,
        "warning": warning,
        "danger": danger,
        "critical": critical,
        "insufficient_data": insufficient_data,
        "mean_corr": mean_corr,
        "mean_composite_score": mean_composite_score,
    }


def _serialize_run_record(run):
    """Maps a persisted DiagnosticRun (with eager-loaded sweep & asset) to a template dict."""
    test_sweep = run.sweep
    asset = test_sweep.transformer_asset
    return {
        "run_id": run.id,
        "id": asset.asset_id,
        "asset_id": asset.asset_id,
        "substation": asset.substation,
        "voltage_rating": asset.voltage_rating,
        "power_rating": asset.power_rating,
        "date": test_sweep.test_date or run.created_at.strftime("%Y-%m-%d %H:%M"),
        "composite_score": round(float(run.composite_score), 1),
        "status": run.status,
        "severity": run.severity,
        "fault_type": run.fault_type,
        "confidence": round(float(run.confidence), 1),
        "subband": worst_subband_label(run.per_band),
        "corr": round(float(run.global_correlation), 4),
        "global_correlation": round(float(run.global_correlation), 4),
        "max_dev_db": round(float(run.max_dev_db), 2),
        "shift": round(float(run.max_dev_db), 2),
        "filename": test_sweep.source_filename,
        "action": run.recommendation,
        "warnings": list(run.warnings or []),
    }


def get_fleet_assets(session):
    """Returns DB-backed TransformerAsset cards paired with each asset's latest DiagnosticRun."""
    assets = session.scalars(
        select(TransformerAsset).order_by(TransformerAsset.id.asc())
    ).all()
    if not assets:
        return []

    runs = session.scalars(
        select(DiagnosticRun)
        .options(joinedload(DiagnosticRun.sweep))
        .order_by(DiagnosticRun.created_at.desc(), DiagnosticRun.id.desc())
    ).all()

    latest_run_by_asset_pk = {}
    for run in runs:
        asset_pk = run.sweep.transformer_asset_id
        if asset_pk not in latest_run_by_asset_pk:
            latest_run_by_asset_pk[asset_pk] = run

    fleet_assets = []
    for asset in assets:
        latest_run = latest_run_by_asset_pk.get(asset.id)
        fleet_assets.append({
            "id": asset.id,
            "asset_id": asset.asset_id,
            "substation": asset.substation,
            "voltage_rating": asset.voltage_rating,
            "power_rating": asset.power_rating,
            "has_baseline": asset.baseline_sweep_id is not None,
            "latest_run_id": latest_run.id if latest_run else None,
            "status": latest_run.status if latest_run else None,
            "severity": latest_run.severity if latest_run else None,
            "fault_type": latest_run.fault_type if latest_run else None,
            "corr": round(float(latest_run.global_correlation), 4) if latest_run else None,
            "composite_score": round(float(latest_run.composite_score), 1) if latest_run else None,
            "confidence": round(float(latest_run.confidence), 1) if latest_run else None,
            "max_dev_db": round(float(latest_run.max_dev_db), 2) if latest_run else None,
            "subband": worst_subband_label(latest_run.per_band) if latest_run else "—",
            "date": (
                latest_run.sweep.test_date or latest_run.created_at.strftime("%Y-%m-%d %H:%M")
                if latest_run
                else "—"
            ),
            "recommendation": latest_run.recommendation if latest_run else None,
        })
    return fleet_assets


def _query_all_runs(session):
    return session.scalars(
        select(DiagnosticRun)
        .options(joinedload(DiagnosticRun.sweep).joinedload(Sweep.transformer_asset))
        .order_by(DiagnosticRun.created_at.desc(), DiagnosticRun.id.desc())
    ).all()


def _parse_bool_form_field(value):
    if value is None:
        return False
    return str(value).strip().lower() in TRUTHY_FORM_VALUES


def _clean_metadata_value(value):
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    return text or None


def _extract_metadata_value(metadata, candidate_keys):
    if not isinstance(metadata, dict):
        return None
    for key, val in metadata.items():
        if str(key).strip().lower() in candidate_keys:
            cleaned = _clean_metadata_value(val)
            if cleaned is not None:
                return cleaned
    return None


def _sanitize_upload_filename(raw_filename):
    filename = (raw_filename or "").strip()
    ext = Path(filename).suffix.lower() if filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(
            f"Unsupported file type '{ext or 'none'}'. Only .csv and .xlsx files are supported."
        )
    sanitized = secure_filename(filename)
    if (
        not sanitized
        or sanitized.startswith(".")
        or Path(sanitized).suffix.lower() != ext
        or not Path(sanitized).stem
    ):
        sanitized = f"upload{ext}"
    return sanitized


def _resolve_asset_id(metadata, form_asset_id, sanitized_filename, is_multi_sweep):
    meta_id = _extract_metadata_value(metadata, _META_ASSET_ID_KEYS)
    if meta_id:
        return meta_id
    cleaned_form_id = (form_asset_id or "").strip()
    if cleaned_form_id:
        return cleaned_form_id
    if is_multi_sweep:
        return "UNASSIGNED"
    return Path(sanitized_filename).stem or "UNASSIGNED"


def _get_or_create_asset(session, asset_id):
    asset = session.scalar(
        select(TransformerAsset).where(TransformerAsset.asset_id == asset_id)
    )
    if asset is None:
        asset = TransformerAsset(asset_id=asset_id)
        session.add(asset)
        session.flush()
    return asset


def _build_native_arrays(sweep_df):
    phases = None
    if "Phase" in sweep_df.columns:
        phases = [None if pd.isna(v) else float(v) for v in sweep_df["Phase"].tolist()]
    return {
        "frequencies": [float(v) for v in sweep_df["Frequency"].tolist()],
        "magnitudes": [float(v) for v in sweep_df["Magnitude"].tolist()],
        "phases": phases,
    }


def _sweep_to_df(sweep):
    return pd.DataFrame({
        "Frequency": sweep.frequencies,
        "Magnitude": sweep.magnitudes,
    })


def _max_upload_size_message():
    max_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
    return f"File size exceeds the maximum allowed limit of {max_mb} MB."


def _read_upload_bytes(uploaded_file):
    if hasattr(uploaded_file.stream, "seek"):
        try:
            uploaded_file.stream.seek(0)
        except Exception:
            pass
    raw_bytes = uploaded_file.stream.read(MAX_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValidationError(_max_upload_size_message())
    if not raw_bytes:
        raise ValidationError("The uploaded file is empty.")
    return raw_bytes


def _load_run_for_alignment(session, run_id):
    return session.scalar(
        select(DiagnosticRun)
        .options(
            joinedload(DiagnosticRun.sweep).joinedload(Sweep.transformer_asset),
            joinedload(DiagnosticRun.baseline_sweep),
        )
        .where(DiagnosticRun.id == run_id)
    )


def _register_routes(app):
    @app.context_processor
    def _inject_ui_helpers():
        return {
            "status_style": get_status_style,
            "ccf_text_class": get_ccf_text_class,
            "format_freq": format_frequency,
        }

    def _render_standby_workbench(
        session,
        error=None,
        baseline_confirmation=None,
        status_code=200,
    ):
        fleet_assets = get_fleet_assets(session)
        return (
            render_template(
                "index.html",
                status=None,
                active_run_id=None,
                warnings=[],
                upload_runs=[],
                native_point_count=None,
                native_freq_min=None,
                native_freq_max=None,
                fleet_assets=fleet_assets,
                error=error,
                baseline_confirmation=baseline_confirmation,
                active_page="workbench",
            ),
            status_code,
        )

    def _render_active_workbench(aligned, fleet_assets, upload_runs=None):
        return render_template(
            "index.html",
            active_run_id=aligned["run_id"],
            warnings=aligned["warnings"],
            upload_runs=upload_runs or [],
            native_point_count=aligned["native_point_count"],
            native_freq_min=aligned["native_freq_min"],
            native_freq_max=aligned["native_freq_max"],
            fleet_assets=fleet_assets,
            error=None,
            baseline_confirmation=None,
            status=aligned["status"],
            severity=aligned["severity"],
            transformerId=aligned["transformer_id"],
            date_now=aligned["test_date"],
            corr=round(float(aligned["correlation"]), 4),
            shift=round(float(aligned["shift"]), 2),
            freq=aligned["frequencies"],
            healthy=aligned["magnitude_healthy"],
            faulty=aligned["magnitude_uploaded"],
            confidence=round(float(aligned["confidence"]), 1),
            composite_score=round(float(aligned["composite_score"]), 1),
            per_band=aligned["per_band"],
            fault_type=aligned["fault_type"],
            recommendation=aligned["recommendation"],
            source_filename=aligned["source_filename"],
            winding_type=aligned["winding_type"],
            active_page="workbench",
        )

    @app.errorhandler(RequestEntityTooLarge)
    def _handle_request_too_large(_err):
        session_factory = app.extensions["session_factory"]
        with session_factory() as session:
            return _render_standby_workbench(
                session,
                error=_max_upload_size_message(),
                status_code=400,
            )

    @app.route("/")
    def index():
        """Renders the DB-backed editorial landing experience and instrument overview."""
        session_factory = app.extensions["session_factory"]
        with session_factory() as session:
            fleet_assets = get_fleet_assets(session)
            runs = _query_all_runs(session)
            records = [_serialize_run_record(run) for run in runs]
            stats = compute_fleet_stats(records)

            preview_run = None
            if runs:
                selected_run = next(
                    (r for r in runs if r.status in ("Critical", "Danger", "Warning")),
                    runs[0],
                )
                # Load baseline_sweep for alignment
                selected_full = session.scalar(
                    select(DiagnosticRun)
                    .options(
                        joinedload(DiagnosticRun.sweep).joinedload(Sweep.transformer_asset),
                        joinedload(DiagnosticRun.baseline_sweep),
                    )
                    .where(DiagnosticRun.id == selected_run.id)
                )
                if selected_full is not None:
                    preview_run = align_diagnostic_run(selected_full)

        return render_template(
            "landing.html",
            records=records,
            fleet_assets=fleet_assets,
            stats=stats,
            preview_run=preview_run,
            active_page="landing",
        )

    @app.route("/history")
    def history():
        """Renders one append-only row per immutable Diagnostic Run (newest first)."""
        session_factory = app.extensions["session_factory"]
        with session_factory() as session:
            runs = _query_all_runs(session)
            records = [_serialize_run_record(run) for run in runs]
            stats = compute_fleet_stats(records)
            substation_count = len({r["substation"] for r in records if r["substation"]})

        return render_template(
            "history.html",
            records=records,
            stats=stats,
            substation_count=substation_count,
            active_page="history",
        )

    @app.route("/inspect/<asset_or_run_id>")
    def inspect_asset(asset_or_run_id):
        """Strictly read-only inspection of a Diagnostic Run ID or Transformer Asset's latest run."""
        session_factory = app.extensions["session_factory"]
        with session_factory() as session:
            run = None
            error_message = None

            if _INT_ID_RE.fullmatch(asset_or_run_id):
                run_id = int(asset_or_run_id)
                run = session.scalar(
                    select(DiagnosticRun)
                    .options(
                        joinedload(DiagnosticRun.sweep).joinedload(Sweep.transformer_asset),
                        joinedload(DiagnosticRun.baseline_sweep),
                    )
                    .where(DiagnosticRun.id == run_id)
                )
                if run is None:
                    error_message = f"Diagnostic run #{run_id} was not found."
            else:
                asset = session.scalar(
                    select(TransformerAsset).where(TransformerAsset.asset_id == asset_or_run_id)
                )
                if asset is None:
                    error_message = f"Transformer asset '{asset_or_run_id}' was not found."
                else:
                    run = session.scalar(
                        select(DiagnosticRun)
                        .join(Sweep, DiagnosticRun.sweep_id == Sweep.id)
                        .options(
                            joinedload(DiagnosticRun.sweep).joinedload(Sweep.transformer_asset),
                            joinedload(DiagnosticRun.baseline_sweep),
                        )
                        .where(Sweep.transformer_asset_id == asset.id)
                        .order_by(DiagnosticRun.created_at.desc(), DiagnosticRun.id.desc())
                        .limit(1)
                    )
                    if run is None:
                        error_message = f"Transformer asset '{asset_or_run_id}' has no diagnostic runs yet."

            if run is None:
                return _render_standby_workbench(session, error=error_message, status_code=404)

            fleet_assets = get_fleet_assets(session)
            aligned = align_diagnostic_run(run)

        return _render_active_workbench(aligned, fleet_assets, upload_runs=[])

    @app.route("/about")
    def about():
        return render_template("about.html", active_page="standards")

    @app.route("/diagram")
    def diagram():
        """Serves the interactive isometric SFRA Diagnostic Comparator anatomy diagram."""
        theme = request.args.get("theme", "dark").lower()
        filename = "sfra-comparator-light.html" if theme == "light" else "sfra-comparator.html"
        diagram_path = os.path.join(BASE_DIR, "app", "static", "diagram", filename)
        if os.path.exists(diagram_path):
            return send_file(diagram_path)
        return "Diagram not found", 404

    @app.route("/logos")
    def logos():
        """Renders the Anthropic Logo Concepts Showcase & Selection Gallery."""
        return render_template("logos.html", active_page="logos")

    @app.route("/prototype/layout")
    def prototype_layout():
        variant = request.args.get("variant", "A").upper()
        if variant not in ["A", "B", "C"]:
            variant = "A"
        view = request.args.get("view", "workbench").lower()
        if view not in ["workbench", "history", "standards", "landing"]:
            view = "workbench"
        return render_template("prototype_layout.html", variant=variant, view=view)

    @app.route("/analysis")
    def diagnosis_dashboard():
        session_factory = app.extensions["session_factory"]
        with session_factory() as session:
            return _render_standby_workbench(session)

    @app.route("/analyze", methods=["POST"])
    def analyze():
        session_factory = app.extensions["session_factory"]
        with session_factory() as session:
            try:
                uploaded_file = request.files.get("file")
                if not uploaded_file or not (uploaded_file.filename or "").strip():
                    raise ValidationError("No file selected. Please upload a .csv or .xlsx sweep file.")

                sanitized_filename = _sanitize_upload_filename(uploaded_file.filename)
                raw_bytes = _read_upload_bytes(uploaded_file)

                stream = io.BytesIO(raw_bytes)
                stream.name = sanitized_filename

                multi_sweep_warnings = []
                sweeps = load_fra_data(
                    stream,
                    return_sweeps=True,
                    warnings_out=multi_sweep_warnings,
                )

                form_asset_id = request.form.get("asset_id")
                is_baseline = _parse_bool_form_field(request.form.get("is_baseline"))

                if is_baseline:
                    if len(sweeps) != 1 or multi_sweep_warnings:
                        raise ValidationError(
                            "Healthy baseline uploads must contain a single valid sweep with no skipped groups."
                        )
                    sweep_entry = sweeps[0]
                    sweep_df = sweep_entry["data"]
                    metadata = sweep_entry.get("metadata") or {}

                    baseline_warnings = []
                    preprocess_sweep(
                        sweep_df,
                        source_path=sanitized_filename,
                        warnings_out=baseline_warnings,
                    )
                    raw_arrays = _build_native_arrays(sweep_df)

                    asset_id = _resolve_asset_id(
                        metadata,
                        form_asset_id,
                        sanitized_filename,
                        is_multi_sweep=False,
                    )
                    asset = _get_or_create_asset(session, asset_id)

                    baseline_sweep = Sweep(
                        transformer_asset_id=asset.id,
                        winding_type=_extract_metadata_value(metadata, _META_WINDING_KEYS),
                        test_date=_extract_metadata_value(metadata, _META_DATE_KEYS),
                        source_filename=sanitized_filename,
                        is_baseline=True,
                        is_system_default=False,
                        frequencies=raw_arrays["frequencies"],
                        magnitudes=raw_arrays["magnitudes"],
                        phases=raw_arrays["phases"],
                        warnings=baseline_warnings,
                    )
                    session.add(baseline_sweep)
                    session.flush()

                    asset.baseline_sweep_id = baseline_sweep.id
                    session.commit()

                    return _render_standby_workbench(
                        session,
                        baseline_confirmation={
                            "asset_id": asset.asset_id,
                            "sweep_id": baseline_sweep.id,
                        },
                        status_code=200,
                    )

                is_multi_sweep = len(sweeps) > 1 or bool(multi_sweep_warnings)
                canonical_sweep = get_canonical_reference_sweep(session)

                created_runs = []
                upload_runs = []

                for sweep_entry in sweeps:
                    sweep_df = sweep_entry["data"]
                    metadata = sweep_entry.get("metadata") or {}

                    asset_id = _resolve_asset_id(
                        metadata,
                        form_asset_id,
                        sanitized_filename,
                        is_multi_sweep=is_multi_sweep,
                    )
                    asset = _get_or_create_asset(session, asset_id)

                    baseline_sweep = None
                    if asset.baseline_sweep_id is not None:
                        baseline_sweep = session.get(Sweep, asset.baseline_sweep_id)
                    if baseline_sweep is None:
                        baseline_sweep = canonical_sweep
                    if baseline_sweep is None:
                        raise ValidationError(
                            "No healthy baseline or canonical reference sweep is available for comparison."
                        )

                    baseline_df = _sweep_to_df(baseline_sweep)
                    pipeline_results = run_pipeline(
                        sweep_df,
                        baseline_data=baseline_df,
                        generate_pdf=False,
                    )
                    result = pipeline_results[0]
                    raw_sweep = result["raw_sweep"]
                    sweep_warnings = list(result.get("sweep_warnings") or [])
                    run_warnings = list(result.get("warnings") or []) + list(multi_sweep_warnings)

                    sweep_row = Sweep(
                        transformer_asset_id=asset.id,
                        winding_type=_extract_metadata_value(metadata, _META_WINDING_KEYS),
                        test_date=_extract_metadata_value(metadata, _META_DATE_KEYS),
                        source_filename=sanitized_filename,
                        is_baseline=False,
                        is_system_default=False,
                        frequencies=list(raw_sweep["frequencies"]),
                        magnitudes=list(raw_sweep["magnitudes"]),
                        phases=list(raw_sweep["phases"]) if raw_sweep.get("phases") is not None else None,
                        warnings=sweep_warnings,
                    )
                    session.add(sweep_row)
                    session.flush()

                    run_row = DiagnosticRun(
                        sweep_id=sweep_row.id,
                        baseline_sweep_id=baseline_sweep.id,
                        status=str(result["status"]),
                        severity=str(result["severity"]),
                        composite_score=float(result["composite_score"]),
                        global_correlation=float(result["correlation"]),
                        max_dev_db=float(result["shift"]),
                        fault_type=str(result["fault_type"]),
                        confidence=float(result["confidence"]),
                        per_band=dict(result.get("per_band") or {}),
                        warnings=run_warnings,
                        recommendation=str(result.get("recommendation") or ""),
                    )
                    session.add(run_row)
                    session.flush()

                    created_runs.append(run_row)
                    upload_runs.append({
                        "id": run_row.id,
                        "asset_id": asset.asset_id,
                        "status": run_row.status,
                        "composite_score": round(float(run_row.composite_score), 1),
                    })

                session.commit()

                # Worst status first; Python's max() breaks ties by earliest upload order.
                selected_run = max(
                    created_runs,
                    key=lambda r: STATUS_RANK.get(r.status, -1),
                )
                selected_full = _load_run_for_alignment(session, selected_run.id)
                aligned = align_diagnostic_run(selected_full)
                fleet_assets = get_fleet_assets(session)

                return _render_active_workbench(
                    aligned,
                    fleet_assets,
                    upload_runs=upload_runs,
                )

            except RequestEntityTooLarge:
                session.rollback()
                raise
            except ValidationError as exc:
                session.rollback()
                return _render_standby_workbench(
                    session,
                    error=str(exc),
                    status_code=400,
                )
            except Exception as e:
                session.rollback()
                import traceback
                print(traceback.format_exc())
                return f"Internal Server Error: {str(e)}", 500

    @app.route("/reports/<int:run_id>.pdf")
    def download_run_report(run_id):
        """Streams an IEEE C57.149 PDF report from memory for a persisted Diagnostic Run."""
        session_factory = app.extensions["session_factory"]
        with session_factory() as session:
            stmt = (
                select(DiagnosticRun)
                .options(
                    joinedload(DiagnosticRun.sweep).joinedload(Sweep.transformer_asset),
                    joinedload(DiagnosticRun.baseline_sweep),
                )
                .where(DiagnosticRun.id == run_id)
            )
            run = session.scalar(stmt)
            if run is None:
                return "Report not found", 404
            aligned = align_diagnostic_run(run)

        pdf_buffer = io.BytesIO()
        generate_report(aligned, output_buffer=pdf_buffer)
        return send_file(
            pdf_buffer,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"fra-report-{run_id}.pdf",
        )


def create_app(test_config=None, init_db_on_startup=True):
    """Application factory with isolated database configuration and optional startup init/seed."""
    flask_app = Flask(__name__)
    flask_app.config["DATABASE_URL"] = get_default_database_url()
    # Allow a 10 MB file payload plus multipart form overhead; exact file size is validated in /analyze.
    flask_app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES + 64 * 1024
    if test_config:
        flask_app.config.update(test_config)

    engine = create_db_engine(flask_app.config["DATABASE_URL"])
    session_factory = create_session_factory(engine)
    init_lock = threading.Lock()

    flask_app.extensions["db_engine"] = engine
    flask_app.extensions["session_factory"] = session_factory
    flask_app.extensions["db_initialized"] = False

    def _ensure_db_initialized():
        if flask_app.extensions["db_initialized"]:
            return
        with init_lock:
            if flask_app.extensions["db_initialized"]:
                return
            init_db(engine)
            with session_factory() as session:
                seed_database(session)
            flask_app.extensions["db_initialized"] = True

    if init_db_on_startup:
        _ensure_db_initialized()

    @flask_app.before_request
    def _lazy_init_db():
        if not flask_app.extensions["db_initialized"]:
            _ensure_db_initialized()

    _register_routes(flask_app)
    return flask_app


app = create_app(init_db_on_startup=False)

if __name__ == "__main__":
    app.run(debug=True, port=5000)
