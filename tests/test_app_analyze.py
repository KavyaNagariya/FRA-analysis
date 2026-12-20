import io
from pathlib import Path

import pypdf
import pytest
from sqlalchemy import func, select

from app.app import create_app
from src.data_loader import MAX_UPLOAD_BYTES
from src.db import DiagnosticRun, Sweep, TransformerAsset

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
FIXTURES_DIR = PROJECT_ROOT / "tests" / "fixtures"


@pytest.fixture
def isolated_app(tmp_path):
    db_path = tmp_path / "analyze_test.db"
    app = create_app(
        test_config={
            "TESTING": True,
            "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
        },
        init_db_on_startup=True,
    )
    yield app
    app.extensions["db_engine"].dispose()


def _snapshot_data_dir():
    return sorted(str(p.relative_to(DATA_DIR)) for p in DATA_DIR.rglob("*"))


def test_analyze_rejects_missing_file_with_400_and_fleet_assets(isolated_app):
    client = isolated_app.test_client()
    resp = client.post("/analyze", data={}, content_type="multipart/form-data")
    assert resp.status_code == 400
    html = resp.get_data(as_text=True)
    assert "TX-765KV-MAIN-01" in html
    assert 'role="alert"' in html


@pytest.mark.parametrize(
    "filename,fixture_name",
    [
        ("legacy.xls", None),
        ("empty.csv", "empty.csv"),
        ("non_fra.csv", "non_fra.csv"),
        ("one_point.csv", "one_point.csv"),
        ("zero_numeric.csv", "zero_numeric.csv"),
    ],
)
def test_analyze_rejects_hard_validation_errors_with_400(isolated_app, filename, fixture_name):
    before = _snapshot_data_dir()
    client = isolated_app.test_client()
    payload = (FIXTURES_DIR / fixture_name).read_bytes() if fixture_name else b"Frequency,Magnitude\n20,-10\n100,-20\n"

    resp = client.post(
        "/analyze",
        data={"file": (io.BytesIO(payload), filename)},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    html = resp.get_data(as_text=True)
    assert 'role="alert"' in html
    assert "TX-765KV-MAIN-01" in html
    assert _snapshot_data_dir() == before

    with isolated_app.extensions["session_factory"]() as session:
        assert session.scalar(select(func.count(DiagnosticRun.id))) == 3


def test_analyze_rejects_oversize_upload_with_400_not_413(isolated_app):
    before = _snapshot_data_dir()
    client = isolated_app.test_client()
    oversize_payload = b"Frequency_Hz,Magnitude_dB\n" + (b"20,-10\n" * ((MAX_UPLOAD_BYTES // 7) + 200))
    assert len(oversize_payload) > MAX_UPLOAD_BYTES

    resp = client.post(
        "/analyze",
        data={"file": (io.BytesIO(oversize_payload), "huge.csv")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    html = resp.get_data(as_text=True)
    assert "10 mb" in html.lower()
    assert "TX-765KV-MAIN-01" in html
    assert _snapshot_data_dir() == before


def test_analyze_rejects_multi_sweep_and_skipped_group_baseline_uploads(isolated_app):
    client = isolated_app.test_client()

    # Multi-sweep with 2 valid sweeps cannot be saved as a baseline
    multi_csv = (DATA_DIR / "FRA_Mock_Data_001.csv").read_bytes()
    resp_multi = client.post(
        "/analyze",
        data={"file": (io.BytesIO(multi_csv), "multi.csv"), "is_baseline": "1"},
        content_type="multipart/form-data",
    )
    assert resp_multi.status_code == 400
    assert 'role="alert"' in resp_multi.get_data(as_text=True)
    assert "TX-765KV-MAIN-01" in resp_multi.get_data(as_text=True)

    # Partial multi-sweep (1 valid + 1 skipped group) cannot be saved as a baseline
    partial_csv = (FIXTURES_DIR / "partial_multisweep.csv").read_bytes()
    resp_partial = client.post(
        "/analyze",
        data={"file": (io.BytesIO(partial_csv), "partial.csv"), "is_baseline": "true"},
        content_type="multipart/form-data",
    )
    assert resp_partial.status_code == 400
    assert 'role="alert"' in resp_partial.get_data(as_text=True)
    assert "TX-765KV-MAIN-01" in resp_partial.get_data(as_text=True)

    with isolated_app.extensions["session_factory"]() as session:
        assert session.scalar(select(func.count(DiagnosticRun.id))) == 3
        assert session.scalar(select(func.count(Sweep.id))) == 3


def test_analyze_request_entity_too_large_returns_400_with_workbench(isolated_app):
    isolated_app.config["MAX_CONTENT_LENGTH"] = 512
    client = isolated_app.test_client()
    payload = b"Frequency_Hz,Magnitude_dB\n" + (b"20,-10\n" * 200)
    resp = client.post(
        "/analyze",
        data={"file": (io.BytesIO(payload), "big.csv")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    html = resp.get_data(as_text=True)
    assert "10 mb" in html.lower()
    assert "TX-765KV-MAIN-01" in html


def test_workbench_and_landing_forms_match_contract(isolated_app):
    client = isolated_app.test_client()

    wb_html = client.get("/analysis").get_data(as_text=True)
    assert 'name="file"' in wb_html
    assert 'name="asset_id"' in wb_html
    assert 'name="is_baseline"' in wb_html

    landing_html = client.get("/").get_data(as_text=True)
    form_start = landing_html.index('<form action="/analyze"')
    form_end = landing_html.index("</form>", form_start)
    landing_form = landing_html[form_start:form_end]
    assert 'name="file"' in landing_form
    assert 'name="asset_id"' not in landing_form
    assert 'name="is_baseline"' not in landing_form


def test_analyze_baseline_assignment_does_not_create_run_or_mutate_canonical(isolated_app):
    before = _snapshot_data_dir()
    client = isolated_app.test_client()

    # Use canonical healthy curve as custom baseline for TX-765KV-MAIN-01 (and test "on" truthy value)
    # Also test sparse sweep baseline to confirm sweep-intrinsic warnings are stored on Sweep.warnings
    sparse_bytes = (FIXTURES_DIR / "sparse_9pt.csv").read_bytes()
    with isolated_app.extensions["session_factory"]() as session:
        orig_canonical = session.scalar(select(Sweep).where(Sweep.is_system_default.is_(True)))
        orig_canonical_id = orig_canonical.id

    resp = client.post(
        "/analyze",
        data={
            "file": (io.BytesIO(sparse_bytes), "my_baseline.CSV"),
            "asset_id": "TX-765KV-MAIN-01",
            "is_baseline": "on",
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    assert _snapshot_data_dir() == before
    html = resp.get_data(as_text=True)
    assert "Healthy Baseline Assigned" in html
    assert "TX-765KV-MAIN-01" in html

    with isolated_app.extensions["session_factory"]() as session:
        assert session.scalar(select(func.count(DiagnosticRun.id))) == 3
        asset = session.scalar(
            select(TransformerAsset).where(TransformerAsset.asset_id == "TX-765KV-MAIN-01")
        )
        assert asset.baseline_sweep_id != orig_canonical_id

        new_baseline = session.get(Sweep, asset.baseline_sweep_id)
        assert new_baseline.is_baseline is True
        assert new_baseline.is_system_default is False
        assert len(new_baseline.frequencies) == 9
        baseline_codes = {w["code"] for w in new_baseline.warnings}
        assert "sparse_sweep" in baseline_codes
        assert "smoothing_skipped" in baseline_codes
        assert "partial_subband_coverage" not in baseline_codes

        orig_canonical_after = session.get(Sweep, orig_canonical_id)
        assert orig_canonical_after.is_system_default is True

        # Uploading a new asset still falls back to untouched canonical reference
        canonical_count = session.scalar(
            select(func.count(Sweep.id)).where(Sweep.is_system_default.is_(True))
        )
        assert canonical_count == 1

    # Assign a real 500-point baseline to a brand new asset and verify next analysis uses it
    healthy_bytes = (DATA_DIR / "fra_healthy.csv").read_bytes()
    resp_new_base = client.post(
        "/analyze",
        data={
            "file": (io.BytesIO(healthy_bytes), "日本語.csv"),
            "asset_id": "TX-CUSTOM-09",
            "is_baseline": "yes",
        },
        content_type="multipart/form-data",
    )
    assert resp_new_base.status_code == 200

    with isolated_app.extensions["session_factory"]() as session:
        custom_asset = session.scalar(
            select(TransformerAsset).where(TransformerAsset.asset_id == "TX-CUSTOM-09")
        )
        assert custom_asset is not None
        custom_baseline_id = custom_asset.baseline_sweep_id
        custom_baseline = session.get(Sweep, custom_baseline_id)
        assert custom_baseline.source_filename == "upload.csv"
        assert custom_baseline.is_baseline is True
        assert custom_baseline.is_system_default is False
        assert len(custom_baseline.frequencies) == 500

    # Analyzing healthy curve against TX-CUSTOM-09 should record baseline_sweep_id == custom_baseline_id
    resp_run = client.post(
        "/analyze",
        data={
            "file": (io.BytesIO(healthy_bytes), "field_check.csv"),
            "asset_id": "TX-CUSTOM-09",
        },
        content_type="multipart/form-data",
    )
    assert resp_run.status_code == 200
    with isolated_app.extensions["session_factory"]() as session:
        latest_run = session.scalar(
            select(DiagnosticRun).order_by(DiagnosticRun.id.desc()).limit(1)
        )
        assert latest_run.baseline_sweep_id == custom_baseline_id
        assert latest_run.status == "Healthy"
        assert latest_run.global_correlation == pytest.approx(1.0, abs=1e-4)


def test_analyze_warning_scoping_and_partial_multisweep_and_reupload(isolated_app):
    client = isolated_app.test_client()

    # 1. Sparse 3-point sweep: sweep-intrinsic warnings on both Sweep and DiagnosticRun,
    #    partial_subband_coverage ONLY on DiagnosticRun.
    sparse3 = (FIXTURES_DIR / "sparse_3pt.csv").read_bytes()
    resp_s3 = client.post(
        "/analyze",
        data={"file": (io.BytesIO(sparse3), "sparse_3pt.csv")},
        content_type="multipart/form-data",
    )
    assert resp_s3.status_code == 200
    html_s3 = resp_s3.get_data(as_text=True)
    assert "sparse_sweep" in html_s3
    assert "smoothing_skipped" in html_s3
    assert "linear_interpolation_fallback" in html_s3
    assert "partial_subband_coverage" in html_s3

    with isolated_app.extensions["session_factory"]() as session:
        run_s3 = session.scalar(select(DiagnosticRun).order_by(DiagnosticRun.id.desc()).limit(1))
        sweep_s3 = session.get(Sweep, run_s3.sweep_id)
        asset_s3 = session.get(TransformerAsset, sweep_s3.transformer_asset_id)
        assert asset_s3.asset_id == "sparse_3pt"
        assert len(sweep_s3.frequencies) == 3

        sweep_codes = {w["code"] for w in sweep_s3.warnings}
        run_codes = {w["code"] for w in run_s3.warnings}
        assert {"sparse_sweep", "smoothing_skipped", "linear_interpolation_fallback"}.issubset(sweep_codes)
        assert "partial_subband_coverage" not in sweep_codes
        assert "partial_subband_coverage" in run_codes

    # 2. Partial multi-sweep: valid sweep persisted, invalid_sweep_skipped ONLY on DiagnosticRun
    partial = (FIXTURES_DIR / "partial_multisweep.csv").read_bytes()
    resp_p = client.post(
        "/analyze",
        data={"file": (io.BytesIO(partial), "partial_multisweep.csv")},
        content_type="multipart/form-data",
    )
    assert resp_p.status_code == 200
    html_p = resp_p.get_data(as_text=True)
    assert "invalid_sweep_skipped" in html_p
    assert "TX-VALID" in html_p

    with isolated_app.extensions["session_factory"]() as session:
        run_p = session.scalar(select(DiagnosticRun).order_by(DiagnosticRun.id.desc()).limit(1))
        sweep_p = session.get(Sweep, run_p.sweep_id)
        assert sweep_p.transformer_asset.asset_id == "TX-VALID"
        assert len(sweep_p.frequencies) == 5
        assert "invalid_sweep_skipped" not in {w["code"] for w in sweep_p.warnings}
        assert "invalid_sweep_skipped" in {w["code"] for w in run_p.warnings}
        count_before_reupload = session.scalar(select(func.count(DiagnosticRun.id)))

    # 3. Re-uploading identical CSV inserts a brand-new Sweep and DiagnosticRun (no dedup)
    resp_p2 = client.post(
        "/analyze",
        data={"file": (io.BytesIO(partial), "partial_multisweep.csv")},
        content_type="multipart/form-data",
    )
    assert resp_p2.status_code == 200
    with isolated_app.extensions["session_factory"]() as session:
        assert session.scalar(select(func.count(DiagnosticRun.id))) == count_before_reupload + 1


def test_analyze_multisweep_worst_status_tie_break_switcher_and_pdf(isolated_app):
    client = isolated_app.test_client()

    # Read canonical healthy & faulty arrays to construct deterministic multi-sweep CSV with Phase
    import pandas as pd

    healthy_df = pd.read_csv(DATA_DIR / "fra_healthy.csv")
    faulty_df = pd.read_csv(DATA_DIR / "fra_faulty.csv")

    part_healthy = healthy_df.assign(
        Transformer_ID="TX-TIE-HEALTHY",
        Winding_Type="HV",
        Test_Date="2026-04-01",
        Phase_deg=-15.0,
    )
    part_faulty_1 = faulty_df.assign(
        Transformer_ID="TX-WORST-FIRST",
        Winding_Type="HV",
        Test_Date="2026-04-02",
        Phase_deg=-30.0,
    )
    part_faulty_2 = faulty_df.assign(
        Transformer_ID="TX-WORST-SECOND",
        Winding_Type="LV",
        Test_Date="2026-04-03",
        Phase_deg=-45.0,
    )
    combined = pd.concat([part_healthy, part_faulty_1, part_faulty_2], ignore_index=True)
    csv_bytes = combined.to_csv(index=False).encode("utf-8")

    resp = client.post(
        "/analyze",
        data={"file": (io.BytesIO(csv_bytes), "fleet_batch.csv")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    # Worst status (Critical/Danger) beats Healthy; earliest tied worst sweep wins
    assert "TX-WORST-FIRST" in html
    assert "Multi-Sweep Upload Runs (3)" in html
    assert "TX-TIE-HEALTHY" in html
    assert "TX-WORST-SECOND" in html

    with isolated_app.extensions["session_factory"]() as session:
        runs = session.scalars(
            select(DiagnosticRun).order_by(DiagnosticRun.id.desc()).limit(3)
        ).all()
        runs = list(reversed(runs))
        assert [r.sweep.transformer_asset.asset_id for r in runs] == [
            "TX-TIE-HEALTHY",
            "TX-WORST-FIRST",
            "TX-WORST-SECOND",
        ]
        # Verify raw native arrays + optional phases persisted
        for r in runs:
            assert len(r.sweep.frequencies) == 500
            assert r.sweep.phases is not None
            assert len(r.sweep.phases) == 500
        active_run_id = runs[1].id
        assert f"/reports/{active_run_id}.pdf" in html
        assert f"/inspect/{runs[0].id}" in html
        assert f"/inspect/{runs[2].id}" in html
        assert f"#{runs[1].id}" in html

    # Newly created active run generates a valid PDF on demand
    pdf_resp = client.get(f"/reports/{active_run_id}.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    assert pdf_resp.data.startswith(b"%PDF-")
    reader = pypdf.PdfReader(io.BytesIO(pdf_resp.data))
    pdf_text = " ".join(page.extract_text() for page in reader.pages)
    assert "TX-WORST-FIRST" in pdf_text


def test_analyze_asset_id_resolution_precedence_and_multisweep_unassigned(isolated_app):
    client = isolated_app.test_client()

    # Multi-sweep without Transformer_ID/Asset_ID metadata and no form asset_id -> "UNASSIGNED"
    csv_bytes = (
        "Winding_Type,Frequency_Hz,Magnitude_dB\n"
        "HV,20,-10\nHV,100,-20\nHV,1000,-30\n"
        "LV,20,-12\nLV,100,-22\nLV,1000,-32\n"
    ).encode("utf-8")

    resp = client.post(
        "/analyze",
        data={"file": (io.BytesIO(csv_bytes), "unnamed_sweeps.csv")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    with isolated_app.extensions["session_factory"]() as session:
        runs = session.scalars(select(DiagnosticRun).order_by(DiagnosticRun.id.desc()).limit(2)).all()
        assert {r.sweep.transformer_asset.asset_id for r in runs} == {"UNASSIGNED"}

    # With form asset_id, metadata still wins over form field when present
    meta_bytes = (
        "Asset_ID,Frequency_Hz,Magnitude_dB\n"
        "TX-META-WINS,20,-10\nTX-META-WINS,100,-20\nTX-META-WINS,1000,-30\n"
    ).encode("utf-8")
    resp2 = client.post(
        "/analyze",
        data={"file": (io.BytesIO(meta_bytes), "file_stem.csv"), "asset_id": "TX-FORM"},
        content_type="multipart/form-data",
    )
    assert resp2.status_code == 200
    with isolated_app.extensions["session_factory"]() as session:
        latest = session.scalar(select(DiagnosticRun).order_by(DiagnosticRun.id.desc()).limit(1))
        assert latest.sweep.transformer_asset.asset_id == "TX-META-WINS"


def test_analyze_accepts_xlsx_in_memory_and_sanitizes_filename_fallback(isolated_app):
    import pandas as pd

    before = _snapshot_data_dir()
    healthy_df = pd.read_csv(DATA_DIR / "fra_healthy.csv")
    xlsx_buffer = io.BytesIO()
    healthy_df.to_excel(xlsx_buffer, index=False)
    xlsx_buffer.seek(0)

    client = isolated_app.test_client()
    resp = client.post(
        "/analyze",
        data={
            "file": (xlsx_buffer, "日本語.xlsx"),
            "asset_id": "TX-XLSX-01",
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    assert _snapshot_data_dir() == before

    with isolated_app.extensions["session_factory"]() as session:
        latest = session.scalar(select(DiagnosticRun).order_by(DiagnosticRun.id.desc()).limit(1))
        assert latest.sweep.transformer_asset.asset_id == "TX-XLSX-01"
        assert latest.sweep.source_filename == "upload.xlsx"
        assert len(latest.sweep.frequencies) == 500
        assert latest.status == "Healthy"

