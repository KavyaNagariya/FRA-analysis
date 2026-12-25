import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
    func,
    select,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)

from src.preprocessor import preprocess_sweep

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_SQLITE_PATH = DATA_DIR / "fra_diagnostics.db"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_default_database_url() -> str:
    """Returns DATABASE_URL from the environment, defaulting to data/fra_diagnostics.db."""
    env_url = os.environ.get("DATABASE_URL")
    if env_url and env_url.strip():
        return env_url.strip()
    return f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"


class Base(DeclarativeBase):
    pass


class TransformerAsset(Base):
    __tablename__ = "transformer_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_id: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    substation: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    voltage_rating: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    power_rating: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    baseline_sweep_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("sweeps.id", use_alter=True, name="fk_transformer_assets_baseline_sweep_id"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    sweeps: Mapped[list["Sweep"]] = relationship(
        "Sweep",
        back_populates="transformer_asset",
        foreign_keys="Sweep.transformer_asset_id",
    )
    baseline_sweep: Mapped[Optional["Sweep"]] = relationship(
        "Sweep",
        foreign_keys=[baseline_sweep_id],
        post_update=True,
    )


class Sweep(Base):
    __tablename__ = "sweeps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transformer_asset_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("transformer_assets.id"), nullable=False, index=True
    )
    winding_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    test_date: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    is_baseline: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_system_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    frequencies: Mapped[list[float]] = mapped_column(JSON, nullable=False)
    magnitudes: Mapped[list[float]] = mapped_column(JSON, nullable=False)
    phases: Mapped[Optional[list[Optional[float]]]] = mapped_column(JSON, nullable=True)
    warnings: Mapped[list[dict[str, str]]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    transformer_asset: Mapped["TransformerAsset"] = relationship(
        "TransformerAsset",
        back_populates="sweeps",
        foreign_keys=[transformer_asset_id],
    )
    diagnostic_runs: Mapped[list["DiagnosticRun"]] = relationship(
        "DiagnosticRun",
        back_populates="sweep",
        foreign_keys="DiagnosticRun.sweep_id",
    )


class DiagnosticRun(Base):
    __tablename__ = "diagnostic_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sweep_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sweeps.id"), nullable=False, index=True
    )
    baseline_sweep_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sweeps.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    composite_score: Mapped[float] = mapped_column(Float, nullable=False)
    global_correlation: Mapped[float] = mapped_column(Float, nullable=False)
    max_dev_db: Mapped[float] = mapped_column(Float, nullable=False)
    fault_type: Mapped[str] = mapped_column(String(128), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    per_band: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    warnings: Mapped[list[dict[str, str]]] = mapped_column(JSON, default=list, nullable=False)
    recommendation: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    sweep: Mapped["Sweep"] = relationship(
        "Sweep",
        back_populates="diagnostic_runs",
        foreign_keys=[sweep_id],
    )
    baseline_sweep: Mapped["Sweep"] = relationship(
        "Sweep",
        foreign_keys=[baseline_sweep_id],
    )


def create_db_engine(database_url: Optional[str] = None):
    """Creates a SQLAlchemy 2.x engine configured for SQLite or PostgreSQL."""
    url = database_url or get_default_database_url()
    connect_args = {}
    if url.startswith("sqlite"):
        if url.startswith("sqlite:///") and not url.startswith("sqlite:///:memory:"):
            db_path = Path(url.removeprefix("sqlite:///"))
            db_path.parent.mkdir(parents=True, exist_ok=True)
        connect_args["check_same_thread"] = False
    engine = create_engine(url, connect_args=connect_args, future=True)

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def create_session_factory(engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def init_db(engine) -> None:
    """Creates all relational tables if they do not already exist."""
    Base.metadata.create_all(bind=engine)


def get_canonical_reference_sweep(session: Session) -> Optional[Sweep]:
    """Resolves strictly to the earliest immutable is_system_default=True sweep."""
    stmt = (
        select(Sweep)
        .where(Sweep.is_system_default.is_(True))
        .order_by(Sweep.id.asc())
        .limit(1)
    )
    return session.scalar(stmt)


def _make_diagnostic_run(sweep_id: int, baseline_sweep_id: int, result: dict[str, Any]) -> DiagnosticRun:
    return DiagnosticRun(
        sweep_id=sweep_id,
        baseline_sweep_id=baseline_sweep_id,
        status=str(result["status"]),
        severity=str(result["severity"]),
        composite_score=float(result["composite_score"]),
        global_correlation=float(result["correlation"]),
        max_dev_db=float(result["shift"]),
        fault_type=str(result["fault_type"]),
        confidence=float(result["confidence"]),
        per_band=dict(result.get("per_band") or {}),
        warnings=list(result.get("warnings") or []),
        recommendation=str(result.get("recommendation") or ""),
    )


def _make_sweep(
    transformer_asset_id: int,
    source_filename: str,
    result: dict[str, Any],
    is_baseline: bool = False,
    is_system_default: bool = False,
) -> Sweep:
    raw_sweep = result["raw_sweep"]
    return Sweep(
        transformer_asset_id=transformer_asset_id,
        winding_type=result.get("winding_type"),
        test_date=result.get("test_date"),
        source_filename=source_filename,
        is_baseline=is_baseline,
        is_system_default=is_system_default,
        frequencies=list(raw_sweep["frequencies"]),
        magnitudes=list(raw_sweep["magnitudes"]),
        phases=list(raw_sweep["phases"]) if raw_sweep.get("phases") is not None else None,
        warnings=list(result.get("sweep_warnings") or []),
    )


def seed_database(session: Session) -> bool:
    """
    Idempotently seeds the database only when transformer_assets is empty.
    Returns True if seeding ran, False if already populated.
    """
    existing_count = session.scalar(select(func.count(TransformerAsset.id))) or 0
    if existing_count > 0:
        return False

    from src.pipeline import run_pipeline

    healthy_path = DATA_DIR / "fra_healthy.csv"
    faulty_path = DATA_DIR / "fra_faulty.csv"
    multi_path = DATA_DIR / "FRA_Mock_Data_001.csv"

    # 1. Canonical healthy asset + immutable canonical reference sweep (self-comparison run)
    healthy_result = run_pipeline(healthy_path, baseline_data=healthy_path, generate_pdf=False)[0]
    asset_main = TransformerAsset(asset_id="TX-765KV-MAIN-01", voltage_rating="765 kV")
    session.add(asset_main)
    session.flush()

    canonical_sweep = _make_sweep(
        transformer_asset_id=asset_main.id,
        source_filename="fra_healthy.csv",
        result=healthy_result,
        is_baseline=True,
        is_system_default=True,
    )
    session.add(canonical_sweep)
    session.flush()

    asset_main.baseline_sweep_id = canonical_sweep.id
    session.add(_make_diagnostic_run(canonical_sweep.id, canonical_sweep.id, healthy_result))

    # Build baseline DataFrame from stored canonical native arrays
    canonical_df = _sweep_to_dataframe(canonical_sweep)

    # 2. Faulty canonical sample asset vs canonical reference
    faulty_result = run_pipeline(faulty_path, baseline_data=canonical_df, generate_pdf=False)[0]
    asset_gsu = TransformerAsset(asset_id="TX-400KV-GSU-02", voltage_rating="400 kV")
    session.add(asset_gsu)
    session.flush()

    gsu_sweep = _make_sweep(
        transformer_asset_id=asset_gsu.id,
        source_filename="fra_faulty.csv",
        result=faulty_result,
    )
    session.add(gsu_sweep)
    session.flush()
    session.add(_make_diagnostic_run(gsu_sweep.id, canonical_sweep.id, faulty_result))

    # 3. Multi-sweep sample asset (first sweep only) vs canonical reference
    auto_results = run_pipeline(multi_path, baseline_data=canonical_df, generate_pdf=False)
    first_auto_result = auto_results[0]
    asset_auto = TransformerAsset(asset_id="TX-220KV-AUTO-03", voltage_rating="220 kV")
    session.add(asset_auto)
    session.flush()

    auto_sweep = _make_sweep(
        transformer_asset_id=asset_auto.id,
        source_filename="FRA_Mock_Data_001.csv",
        result=first_auto_result,
    )
    session.add(auto_sweep)
    session.flush()
    session.add(_make_diagnostic_run(auto_sweep.id, canonical_sweep.id, first_auto_result))

    session.commit()
    return True


def _sweep_to_dataframe(sweep: Sweep) -> pd.DataFrame:
    return pd.DataFrame({
        "Frequency": sweep.frequencies,
        "Magnitude": sweep.magnitudes,
    })


def align_diagnostic_run(run: DiagnosticRun) -> dict[str, Any]:
    """
    Shared read-path alignment adapter for PDF rendering and inspection.

    Interpolates stored native test and baseline sweep arrays to the 500-point
    Common Grid without running ML inference, re-scoring, or mutating the DB.
    Maps persisted fields: global_correlation -> "correlation", max_dev_db -> "shift".
    """
    test_sweep = run.sweep
    baseline_sweep = run.baseline_sweep
    asset = test_sweep.transformer_asset

    baseline_prep = preprocess_sweep(_sweep_to_dataframe(baseline_sweep), source_path=baseline_sweep.source_filename)
    test_prep = preprocess_sweep(_sweep_to_dataframe(test_sweep), source_path=test_sweep.source_filename)

    frequencies = [float(v) for v in test_prep["Frequency"].tolist()]
    baseline_magnitudes = baseline_prep["Magnitude"].replace({np.nan: None}).tolist()
    test_magnitudes = test_prep["Magnitude"].replace({np.nan: None}).tolist()

    native_count = int(test_prep.attrs.get("native_point_count", len(test_sweep.frequencies)))
    native_freq_min = float(test_prep.attrs.get("native_freq_min", min(test_sweep.frequencies) if test_sweep.frequencies else 0.0))
    native_freq_max = float(test_prep.attrs.get("native_freq_max", max(test_sweep.frequencies) if test_sweep.frequencies else 0.0))

    return {
        "id": run.id,
        "run_id": run.id,
        "sweep_id": run.sweep_id,
        "baseline_sweep_id": run.baseline_sweep_id,
        "asset_id": asset.asset_id,
        "transformer_id": asset.asset_id,
        "substation": asset.substation,
        "voltage_rating": asset.voltage_rating,
        "power_rating": asset.power_rating,
        "winding_type": test_sweep.winding_type,
        "test_date": test_sweep.test_date or run.created_at.strftime("%Y-%m-%d %H:%M"),
        "sweep_test_date": test_sweep.test_date,
        "source_filename": test_sweep.source_filename,
        "baseline_source_filename": baseline_sweep.source_filename,
        "baseline_is_system_default": bool(baseline_sweep.is_system_default),
        "baseline_test_date": baseline_sweep.test_date,
        "baseline_winding_type": baseline_sweep.winding_type,
        "baseline_label": (
            "Canonical Reference Sweep"
            if baseline_sweep.is_system_default
            else "Healthy Baseline"
        ),
        "created_at": run.created_at,
        "status": run.status,
        "severity": run.severity,
        "composite_score": run.composite_score,
        "correlation": run.global_correlation,
        "shift": run.max_dev_db,
        "fault_type": run.fault_type,
        "confidence": run.confidence,
        "per_band": dict(run.per_band or {}),
        "warnings": list(run.warnings or []),
        "recommendation": run.recommendation,
        "frequencies": frequencies,
        "magnitude_healthy": baseline_magnitudes,
        "magnitude_uploaded": test_magnitudes,
        "native_frequencies": [float(v) for v in test_sweep.frequencies],
        "native_phases": list(test_sweep.phases) if test_sweep.phases is not None else None,
        "baseline_native_frequencies": [float(v) for v in baseline_sweep.frequencies],
        "baseline_native_phases": (
            list(baseline_sweep.phases) if baseline_sweep.phases is not None else None
        ),
        "native_point_count": native_count,
        "native_freq_min": native_freq_min,
        "native_freq_max": native_freq_max,
    }
