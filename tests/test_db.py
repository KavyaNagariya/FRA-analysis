import io
from pathlib import Path
import pytest
from sqlalchemy import inspect, select, func

from src.db import (
    DEFAULT_SQLITE_PATH,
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

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_default_database_url_is_data_dir_sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    url = get_default_database_url()
    assert url.startswith("sqlite:///")
    assert Path(url.removeprefix("sqlite:///")).resolve() == DEFAULT_SQLITE_PATH.resolve()
    assert DEFAULT_SQLITE_PATH.parent == PROJECT_ROOT / "data"
    assert DEFAULT_SQLITE_PATH.name == "fra_diagnostics.db"


def test_database_url_env_override(monkeypatch):
    custom = "sqlite:///C:/tmp/custom_fra.db"
    monkeypatch.setenv("DATABASE_URL", custom)
    assert get_default_database_url() == custom


def test_schema_creation_tables_and_columns(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'schema_test.db').as_posix()}"
    engine = create_db_engine(db_url)
    init_db(engine)

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {"transformer_assets", "sweeps", "diagnostic_runs"}.issubset(tables)

    asset_cols = {c["name"] for c in inspector.get_columns("transformer_assets")}
    assert {
        "id",
        "asset_id",
        "substation",
        "voltage_rating",
        "power_rating",
        "baseline_sweep_id",
        "created_at",
        "updated_at",
    }.issubset(asset_cols)

    sweep_cols = {c["name"] for c in inspector.get_columns("sweeps")}
    assert {
        "id",
        "transformer_asset_id",
        "winding_type",
        "test_date",
        "source_filename",
        "is_baseline",
        "is_system_default",
        "frequencies",
        "magnitudes",
        "phases",
        "warnings",
        "created_at",
    }.issubset(sweep_cols)

    run_cols = {c["name"] for c in inspector.get_columns("diagnostic_runs")}
    assert {
        "id",
        "sweep_id",
        "baseline_sweep_id",
        "status",
        "severity",
        "composite_score",
        "global_correlation",
        "max_dev_db",
        "fault_type",
        "confidence",
        "per_band",
        "warnings",
        "recommendation",
        "created_at",
    }.issubset(run_cols)

    engine.dispose()


def test_seed_database_idempotent_with_real_runs(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'seed_test.db').as_posix()}"
    engine = create_db_engine(db_url)
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as session:
        seed_database(session)
        # Re-run seeding to confirm idempotency
        seed_database(session)

        assets = session.scalars(select(TransformerAsset).order_by(TransformerAsset.id)).all()
        assert [a.asset_id for a in assets] == [
            "TX-765KV-MAIN-01",
            "TX-400KV-GSU-02",
            "TX-220KV-AUTO-03",
        ]
        assert [a.voltage_rating for a in assets] == ["765 kV", "400 kV", "220 kV"]

        assert session.scalar(select(func.count(Sweep.id))) == 3
        assert session.scalar(select(func.count(DiagnosticRun.id))) == 3

        canonical = get_canonical_reference_sweep(session)
        assert canonical is not None
        assert canonical.is_baseline is True
        assert canonical.is_system_default is True
        assert canonical.source_filename == "fra_healthy.csv"
        assert len(canonical.frequencies) == len(canonical.magnitudes)
        assert len(canonical.frequencies) > 100

        main_asset = assets[0]
        assert main_asset.baseline_sweep_id == canonical.id
        main_run = session.scalar(
            select(DiagnosticRun).where(DiagnosticRun.sweep_id == canonical.id)
        )
        assert main_run is not None
        assert main_run.baseline_sweep_id == canonical.id
        assert main_run.status == "Healthy"
        assert main_run.global_correlation == pytest.approx(1.0, abs=1e-4)
        assert main_run.max_dev_db == pytest.approx(0.0, abs=1e-4)
        assert main_run.composite_score == pytest.approx(100.0, abs=1e-2)

        gsu_asset = assets[1]
        gsu_sweep = session.scalar(
            select(Sweep).where(Sweep.transformer_asset_id == gsu_asset.id)
        )
        assert gsu_sweep.source_filename == "fra_faulty.csv"
        assert gsu_sweep.is_baseline is False
        assert gsu_sweep.is_system_default is False
        gsu_run = session.scalar(
            select(DiagnosticRun).where(DiagnosticRun.sweep_id == gsu_sweep.id)
        )
        assert gsu_run.baseline_sweep_id == canonical.id
        assert gsu_run.per_band

        auto_asset = assets[2]
        auto_sweep = session.scalar(
            select(Sweep).where(Sweep.transformer_asset_id == auto_asset.id)
        )
        assert auto_sweep.source_filename == "FRA_Mock_Data_001.csv"
        assert auto_sweep.is_baseline is False
        assert auto_sweep.is_system_default is False
        assert auto_sweep.winding_type == "HV"
        assert auto_sweep.test_date == "2026-03-05"
        assert auto_sweep.phases is not None
        assert len(auto_sweep.phases) == len(auto_sweep.frequencies)
        auto_run = session.scalar(
            select(DiagnosticRun).where(DiagnosticRun.sweep_id == auto_sweep.id)
        )
        assert auto_run.baseline_sweep_id == canonical.id
        assert auto_run.per_band

    engine.dispose()


def test_canonical_reference_fallback_ignores_user_baselines(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'canonical_test.db').as_posix()}"
    engine = create_db_engine(db_url)
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as session:
        seed_database(session)
        canonical_before = get_canonical_reference_sweep(session)
        main_asset = session.scalar(
            select(TransformerAsset).where(TransformerAsset.asset_id == "TX-765KV-MAIN-01")
        )

        # Add a user-uploaded baseline sweep on the same asset
        user_baseline = Sweep(
            transformer_asset_id=main_asset.id,
            source_filename="user_baseline.csv",
            is_baseline=True,
            is_system_default=False,
            frequencies=[20.0, 100.0, 1000.0],
            magnitudes=[-10.0, -12.0, -14.0],
            phases=None,
            warnings=[],
        )
        session.add(user_baseline)
        session.flush()
        main_asset.baseline_sweep_id = user_baseline.id
        session.commit()

        # Canonical fallback must still resolve strictly to the earliest is_system_default=True sweep
        canonical_after = get_canonical_reference_sweep(session)
        assert canonical_after.id == canonical_before.id
        assert canonical_after.source_filename == "fra_healthy.csv"
        assert canonical_after.is_system_default is True

    engine.dispose()


def test_align_diagnostic_run_maps_fields_and_interpolates_without_db_writes(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'align_test.db').as_posix()}"
    engine = create_db_engine(db_url)
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as session:
        seed_database(session)
        run = session.scalar(
            select(DiagnosticRun)
            .join(Sweep, DiagnosticRun.sweep_id == Sweep.id)
            .where(Sweep.source_filename == "FRA_Mock_Data_001.csv")
        )
        assert run is not None

        aligned = align_diagnostic_run(run)

        assert aligned["run_id"] == run.id
        assert aligned["correlation"] == run.global_correlation
        assert aligned["shift"] == run.max_dev_db
        assert aligned["status"] == run.status
        assert aligned["severity"] == run.severity
        assert aligned["composite_score"] == run.composite_score
        assert aligned["fault_type"] == run.fault_type
        assert aligned["confidence"] == run.confidence
        assert aligned["per_band"] == run.per_band
        assert aligned["warnings"] == run.warnings
        assert aligned["recommendation"] == run.recommendation
        assert aligned["transformer_id"] == "TX-220KV-AUTO-03"
        assert aligned["voltage_rating"] == "220 kV"
        assert aligned["winding_type"] == "HV"
        assert aligned["test_date"] == "2026-03-05"
        assert aligned["baseline_label"] == "Canonical Reference Sweep"
        assert aligned["baseline_is_system_default"] is True
        assert aligned["baseline_source_filename"] == "fra_healthy.csv"
        assert aligned["native_phases"] is not None
        assert len(aligned["native_phases"]) == len(aligned["native_frequencies"])
        assert aligned["baseline_native_phases"] is None

        assert len(aligned["frequencies"]) == 500
        assert len(aligned["magnitude_healthy"]) == 500
        assert len(aligned["magnitude_uploaded"]) == 500
        # FRA_Mock_Data_001.csv does not cover the full upper band; out-of-range points must be None (not NaN)
        assert any(v is None for v in aligned["magnitude_uploaded"])
        assert not session.dirty
        assert not session.new

    engine.dispose()
