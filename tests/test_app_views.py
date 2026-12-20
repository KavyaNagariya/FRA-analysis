import pytest
from sqlalchemy import func, select

from app.app import (
    compute_fleet_stats,
    create_app,
    get_status_style,
    worst_subband_label,
)
from src.db import DiagnosticRun, Sweep, TransformerAsset, init_db


@pytest.fixture
def seeded_app(tmp_path):
    db_path = tmp_path / "seeded_views.db"
    app = create_app(
        test_config={
            "TESTING": True,
            "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
        },
        init_db_on_startup=True,
    )
    yield app
    app.extensions["db_engine"].dispose()


@pytest.fixture
def empty_app(tmp_path):
    db_path = tmp_path / "empty_views.db"
    app = create_app(
        test_config={
            "TESTING": True,
            "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
        },
        init_db_on_startup=False,
    )
    init_db(app.extensions["db_engine"])
    # Mark initialized so the lazy before_request hook does not seed the empty DB
    app.extensions["db_initialized"] = True
    yield app
    app.extensions["db_engine"].dispose()


def _create_asset_with_run(
    session,
    asset_id,
    status,
    severity,
    corr=0.95,
    max_dev_db=2.5,
    composite_score=85.0,
    confidence=80.0,
    fault_type="Test Condition",
    per_band=None,
    substation=None,
    voltage_rating=None,
    warnings=None,
    freqs=None,
    mags=None,
):
    asset = session.scalar(select(TransformerAsset).where(TransformerAsset.asset_id == asset_id))
    if asset is None:
        asset = TransformerAsset(
            asset_id=asset_id,
            substation=substation,
            voltage_rating=voltage_rating,
        )
        session.add(asset)
        session.flush()

    sweep = Sweep(
        transformer_asset_id=asset.id,
        source_filename=f"{asset_id.lower()}.csv",
        is_baseline=False,
        is_system_default=False,
        frequencies=freqs or [20.0, 100.0, 1000.0, 10000.0, 100000.0],
        magnitudes=mags or [-40.0, -35.0, -25.0, -45.0, -55.0],
        warnings=[],
    )
    session.add(sweep)
    session.flush()

    run = DiagnosticRun(
        sweep_id=sweep.id,
        baseline_sweep_id=sweep.id,
        status=status,
        severity=severity,
        composite_score=composite_score,
        global_correlation=corr,
        max_dev_db=max_dev_db,
        fault_type=fault_type,
        confidence=confidence,
        per_band=per_band or {},
        warnings=warnings or [],
        recommendation="Inspect test asset.",
    )
    session.add(run)
    session.flush()
    return asset, sweep, run


def test_compute_fleet_stats_empty_and_all_five_statuses():
    empty_stats = compute_fleet_stats([])
    assert empty_stats == {
        "total": 0,
        "healthy": 0,
        "warning": 0,
        "danger": 0,
        "critical": 0,
        "insufficient_data": 0,
        "mean_corr": None,
        "mean_composite_score": None,
    }

    records = [
        {"status": "Healthy", "corr": 0.99, "composite_score": 98.0},
        {"status": "Warning", "corr": 0.94, "composite_score": 80.0},
        {"status": "Danger", "corr": 0.85, "composite_score": 60.0},
        {"status": "Critical", "corr": 0.62, "composite_score": 30.0},
        {"status": "Insufficient Data", "corr": 0.0, "composite_score": 0.0},
    ]
    stats = compute_fleet_stats(records)
    assert stats["total"] == 5
    assert stats["healthy"] == 1
    assert stats["warning"] == 1
    assert stats["danger"] == 1
    assert stats["critical"] == 1
    assert stats["insufficient_data"] == 1
    assert stats["mean_corr"] == round((0.99 + 0.94 + 0.85 + 0.62 + 0.0) / 5, 4)
    assert stats["mean_composite_score"] == round((98.0 + 80.0 + 60.0 + 30.0 + 0.0) / 5, 1)


def test_status_style_explicit_five_statuses_and_neutral_fallback():
    healthy = get_status_style("Healthy")
    warning = get_status_style("Warning")
    danger = get_status_style("Danger")
    critical = get_status_style("Critical")
    insufficient = get_status_style("Insufficient Data")
    unknown = get_status_style("UnexpectedStatus")

    assert "sage" in healthy["badge"]
    assert "ochre" in warning["badge"]
    assert "terracotta" in danger["badge"]
    assert "crimson" in critical["badge"]

    for style in (insufficient, unknown):
        assert "crimson" not in style["badge"]
        assert "crimson" not in style["dot"]
        assert "crimson" not in style["text"]


def test_worst_subband_label_derivation():
    assert worst_subband_label({}) == "—"
    assert worst_subband_label({
        "Low (Core)": {"range": "< 2 kHz", "ccf": None, "status": "Insufficient Data"},
        "Mid (Winding)": {"range": "2 - 100 kHz", "ccf": None, "status": "Insufficient Data"},
    }) == "—"
    assert worst_subband_label({
        "Low (Core)": {"range": "< 2 kHz", "ccf": 0.99, "status": "Healthy"},
        "Mid (Winding)": {"range": "2 - 100 kHz", "ccf": 0.84, "status": "Danger"},
        "High (Insulation)": {"range": "> 100 kHz", "ccf": None, "status": "Insufficient Data"},
    }) == "Mid (Winding) (2 - 100 kHz)"


def test_empty_db_renders_em_dash_stats(empty_app):
    client = empty_app.test_client()

    landing = client.get("/")
    assert landing.status_code == 200
    html_landing = landing.get_data(as_text=True)
    assert "—" in html_landing
    assert "No transformer assets registered yet." in html_landing
    assert "0.95" not in html_landing
    assert "FLEET_RECORDS" not in html_landing

    history = client.get("/history")
    assert history.status_code == 200
    html_history = history.get_data(as_text=True)
    assert "—" in html_history
    assert "No diagnostic runs recorded yet." in html_history
    assert "8 SUBSTATIONS" not in html_history

    standby = client.get("/analysis")
    assert standby.status_code == 200
    assert "No transformer assets registered yet." in standby.get_data(as_text=True)


def test_history_renders_all_five_statuses_newest_first_without_placeholders(empty_app):
    with empty_app.extensions["session_factory"]() as session:
        _, _, r1 = _create_asset_with_run(
            session, "TX-H1", "Healthy", "Low", corr=0.99, composite_score=99.0,
            per_band={"Low (Core)": {"range": "< 2 kHz", "ccf": 0.99, "status": "Healthy"}},
        )
        _, _, r2 = _create_asset_with_run(
            session, "TX-W1", "Warning", "Medium", corr=0.94, composite_score=82.0,
            per_band={"Mid (Winding)": {"range": "2 - 100 kHz", "ccf": 0.94, "status": "Warning"}},
        )
        _, _, r3 = _create_asset_with_run(
            session, "TX-D1", "Danger", "High", corr=0.84, composite_score=64.0,
            per_band={"Mid (Winding)": {"range": "2 - 100 kHz", "ccf": 0.84, "status": "Danger"}},
        )
        _, _, r4 = _create_asset_with_run(
            session, "TX-C1", "Critical", "High", corr=0.71, composite_score=40.0,
            per_band={"Low (Core)": {"range": "< 2 kHz", "ccf": 0.71, "status": "Critical"}},
        )
        _, _, r5 = _create_asset_with_run(
            session, "TX-I1", "Insufficient Data", "Unknown", corr=0.0, composite_score=0.0,
            per_band={"Low (Core)": {"range": "< 2 kHz", "ccf": None, "status": "Insufficient Data"}},
        )
        session.commit()
        run_ids = [r1.id, r2.id, r3.id, r4.id, r5.id]

    client = empty_app.test_client()
    resp = client.get("/history")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    # No disk-scanning placeholder entries or legacy engineer/Health Index labels
    assert "UPLOADED INGESTION" not in html
    assert "Field Technician" not in html
    assert "Health Index" not in html
    assert "Engineer" not in html
    assert "8 SUBSTATIONS" not in html
    assert "Composite Score" in html
    assert "Max Deviation" in html

    # All 5 statuses surfaced in table and filter pills
    for label in ("HEALTHY", "WARNING", "DANGER", "CRITICAL", "INSUFFICIENT DATA"):
        assert label in html

    # Newest run appears before oldest run
    assert html.index(f"/inspect/{run_ids[4]}") < html.index(f"/inspect/{run_ids[0]}")

    # Each row exposes run inspection and PDF report links
    for rid in run_ids:
        assert f"/inspect/{rid}" in html
        assert f"/reports/{rid}.pdf" in html

    # Insufficient Data row uses neutral styling, never crimson
    i_row_start = html.index('data-status="INSUFFICIENT DATA"')
    i_row_end = html.index("</tr>", i_row_start)
    i_row_html = html[i_row_start:i_row_end]
    assert "bg-crimson" not in i_row_html
    assert "text-crimson" not in i_row_html
    assert "—" in i_row_html


def test_landing_and_standby_reflect_live_seeded_db_statuses(seeded_app):
    client = seeded_app.test_client()

    with seeded_app.extensions["session_factory"]() as session:
        runs = session.scalars(select(DiagnosticRun).order_by(DiagnosticRun.id.asc())).all()
        assert len(runs) == 3
        run_by_asset = {r.sweep.transformer_asset.asset_id: r for r in runs}

    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    # Verify previously inverted statuses are now fixed from DB
    assert "TX-765KV-MAIN-01" in html
    assert "TX-400KV-GSU-02" in html
    assert "TX-220KV-AUTO-03" in html
    assert f"Healthy: {run_by_asset['TX-765KV-MAIN-01'].fault_type}" in html
    assert f"Critical: {run_by_asset['TX-400KV-GSU-02'].fault_type}" in html
    assert f"Critical: {run_by_asset['TX-220KV-AUTO-03'].fault_type}" in html

    # Standby workbench also reflects real DB asset statuses
    standby = client.get("/analysis")
    assert standby.status_code == 200
    standby_html = standby.get_data(as_text=True)
    assert f"Healthy: {run_by_asset['TX-765KV-MAIN-01'].fault_type}" in standby_html
    assert f"Critical: {run_by_asset['TX-220KV-AUTO-03'].fault_type}" in standby_html


def test_inspect_integer_run_vs_asset_id_precedence_and_read_only(empty_app):
    with empty_app.extensions["session_factory"]() as session:
        _, _, older_run = _create_asset_with_run(
            session, "TX-MULTI-01", "Healthy", "Low", corr=0.99, max_dev_db=0.5,
            composite_score=99.0, confidence=95.0, fault_type="Older Healthy Run",
        )
        _, _, newer_run = _create_asset_with_run(
            session, "TX-MULTI-01", "Danger", "High", corr=0.83, max_dev_db=9.4,
            composite_score=62.5, confidence=88.0, fault_type="Newer Danger Run",
            warnings=[{"code": "partial_subband_coverage", "message": "HF band missing."}],
        )
        session.commit()
        older_id, newer_id = older_run.id, newer_run.id

    client = empty_app.test_client()

    # Integer ID resolves directly to that run (even when a newer run exists)
    resp_old = client.get(f"/inspect/{older_id}")
    assert resp_old.status_code == 200
    html_old = resp_old.get_data(as_text=True)
    assert "Older Healthy Run" in html_old
    assert f"/reports/{older_id}.pdf" in html_old
    assert "/download-report" not in html_old
    assert "500 Log Points" not in html_old
    assert "Maximum Magnitude Deviation" in html_old
    assert "5 Native Points" in html_old

    # Asset ID resolves to the asset's LATEST run
    resp_asset = client.get("/inspect/TX-MULTI-01")
    assert resp_asset.status_code == 200
    html_asset = resp_asset.get_data(as_text=True)
    assert "Newer Danger Run" in html_asset
    assert f"/reports/{newer_id}.pdf" in html_asset
    assert "partial_subband_coverage" in html_asset
    assert "62.5/100" in html_asset
    assert "88.0%" in html_asset
    # Null-safe Chart.js checks present
    assert "h != null && val != null" in html_asset
    assert "h != null && t != null" in html_asset

    # Verify /inspect is strictly read-only
    with empty_app.extensions["session_factory"]() as session:
        assert session.scalar(select(func.count(TransformerAsset.id))) == 1
        assert session.scalar(select(func.count(Sweep.id))) == 2
        assert session.scalar(select(func.count(DiagnosticRun.id))) == 2


def test_inspect_returns_404_with_honest_error_for_missing_or_runless_asset(empty_app):
    with empty_app.extensions["session_factory"]() as session:
        asset_no_runs = TransformerAsset(asset_id="TX-EMPTY-01", voltage_rating="132 kV")
        session.add(asset_no_runs)
        session.commit()

    client = empty_app.test_client()

    # Unknown integer run ID
    resp_run_404 = client.get("/inspect/99999")
    assert resp_run_404.status_code == 404
    html_run = resp_run_404.get_data(as_text=True)
    assert "99999" in html_run
    assert "not found" in html_run.lower()
    assert "TX-EMPTY-01" in html_run
    assert "/reports/" not in html_run

    # Unknown asset ID
    resp_asset_404 = client.get("/inspect/TX-DOES-NOT-EXIST")
    assert resp_asset_404.status_code == 404
    html_asset = resp_asset_404.get_data(as_text=True)
    assert "TX-DOES-NOT-EXIST" in html_asset
    assert "not found" in html_asset.lower()
    assert "TX-EMPTY-01" in html_asset

    # Asset exists but has no diagnostic runs yet
    resp_empty_404 = client.get("/inspect/TX-EMPTY-01")
    assert resp_empty_404.status_code == 404
    html_empty = resp_empty_404.get_data(as_text=True)
    assert "no diagnostic runs yet" in html_empty.lower()
    assert "TX-EMPTY-01" in html_empty
    assert "/reports/" not in html_empty


def test_inspect_partial_coverage_seeded_asset_uses_null_safe_chart(seeded_app):
    client = seeded_app.test_client()
    resp = client.get("/inspect/TX-220KV-AUTO-03")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "partial_subband_coverage" in html
    assert "null" in html
    assert "h != null && val != null" in html
    assert "item.parsed?.y" in html
    assert "/download-report" not in html
    assert "Peak Resonance Zero Drift" not in html


def test_about_page_uses_four_tier_ccf_thresholds(empty_app):
    client = empty_app.test_client()
    resp = client.get("/about")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "0.98" in html
    assert "0.90" in html
    assert "0.80" in html
    assert "DANGER" in html
    assert "corr >= 0.95" not in html
    assert "corr >= 0.85" not in html
