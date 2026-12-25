import io
from pathlib import Path
import pypdf
import pytest
from sqlalchemy import select

from src.db import DiagnosticRun, TransformerAsset


@pytest.fixture
def isolated_app(tmp_path):
    from app.app import create_app

    db_path = tmp_path / "test_fra.db"
    app = create_app(
        test_config={
            "TESTING": True,
            "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
        },
        init_db_on_startup=True,
    )
    yield app
    app.extensions["db_engine"].dispose()


def test_import_time_app_has_no_db_side_effects(tmp_path, monkeypatch):
    import app.app as app_module

    # Ensure module-level app exists and does not create a legacy raw/ directory
    assert app_module.app is not None
    assert not (Path(__file__).resolve().parent.parent / "raw").exists()

    db_path = tmp_path / "lazy_init.db"
    lazy_app = app_module.create_app(
        test_config={
            "TESTING": True,
            "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
        },
        init_db_on_startup=False,
    )
    try:
        assert not db_path.exists()
        assert lazy_app.extensions["db_initialized"] is False

        client = lazy_app.test_client()
        resp = client.get("/reports/999999.pdf")
        assert resp.status_code == 404
        assert db_path.exists()
        assert lazy_app.extensions["db_initialized"] is True

        # Guard should only initialize once per app
        with lazy_app.extensions["session_factory"]() as session:
            assets = session.scalars(select(TransformerAsset)).all()
            assert len(assets) == 3
    finally:
        lazy_app.extensions["db_engine"].dispose()


def test_reports_endpoint_streams_pdf_from_memory(isolated_app):
    client = isolated_app.test_client()

    with isolated_app.extensions["session_factory"]() as session:
        run = session.scalar(select(DiagnosticRun).order_by(DiagnosticRun.id.asc()))
        assert run is not None
        run_id = run.id
        expected_score = f"{run.composite_score:.1f}"

    resp = client.get(f"/reports/{run_id}.pdf")
    assert resp.status_code == 200
    assert resp.mimetype == "application/pdf"
    assert resp.data.startswith(b"%PDF-")

    reader = pypdf.PdfReader(io.BytesIO(resp.data))
    assert len(reader.pages) == 2
    all_text = " ".join((page.extract_text() or "") for page in reader.pages)
    assert "SFRA Diagnostic Report" in all_text
    assert "COMPOSITE SCORE" in all_text or "Composite Score" in all_text
    assert "Health Integrity Score" not in all_text
    assert expected_score in all_text
    assert "TX-765KV-MAIN-01" in all_text


def test_reports_endpoint_returns_404_for_unknown_run(isolated_app):
    client = isolated_app.test_client()
    resp = client.get("/reports/999999.pdf")
    assert resp.status_code == 404


def test_legacy_download_report_endpoint_is_removed(isolated_app):
    client = isolated_app.test_client()
    resp = client.get("/download-report")
    assert resp.status_code == 404


def test_prototype_stub_template_does_not_reference_download_report():
    stub_path = Path(__file__).resolve().parent.parent / "app" / "templates" / "prototype_view_stub.html"
    content = stub_path.read_text(encoding="utf-8")
    assert "/download-report" not in content
