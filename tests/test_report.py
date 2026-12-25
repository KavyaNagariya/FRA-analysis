import base64
import io
import os
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from PIL import Image as PILImage
import pypdf
import pytest

from src.pipeline import run_pipeline
from src.plotter import generate_comparison_plot
from src.report import generate_report

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def create_dummy_base64_image():
    """Generates a simple dummy base64 PNG string."""
    buf = io.BytesIO()
    img = PILImage.new("RGB", (400, 200), color=(56, 189, 248))
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{b64}"


@pytest.fixture
def sample_analysis_result():
    return {
        "run_id": 42,
        "sweep_id": 42,
        "baseline_sweep_id": 1,
        "baseline_source_filename": "fra_healthy.csv",
        "baseline_is_system_default": True,
        "baseline_label": "Canonical Reference Sweep",
        "status": "Warning",
        "severity": "Medium",
        "fault_type": "Insulation Degradation",
        "correlation": 0.9412,
        "shift": 4.56,
        "confidence": 88.5,
        "composite_score": 79.4,
        "per_band": {
            "Low (Core)": {
                "range": "< 2 kHz",
                "ccf": 0.9950,
                "max_dev": 0.85,
                "status": "Healthy",
            },
            "Mid (Winding)": {
                "range": "2 - 100 kHz",
                "ccf": 0.9820,
                "max_dev": 1.20,
                "status": "Healthy",
            },
            "High (Insulation)": {
                "range": "> 100 kHz",
                "ccf": 0.8920,
                "max_dev": 4.56,
                "status": "Warning",
            },
        },
        "warnings": [],
        "recommendation": (
            "Schedule a DGA (Dissolved Gas Analysis) within 30 days to evaluate "
            "dielectric insulation condition."
        ),
        "transformer_id": "TX-9001",
        "test_date": "2026-10-02",
        "source_filename": "sample_tx9001.csv",
    }


def _extract_pdf_text(path_or_bytes):
    reader = pypdf.PdfReader(path_or_bytes)
    text = " ".join((page.extract_text() or "") for page in reader.pages)
    return reader, text


def test_generate_report_with_base64_bode_plot(tmp_path, sample_analysis_result):
    """Verifies that a base64-encoded Bode plot is decoded and embedded into a 2-page A4 PDF."""
    pdf_path = str(tmp_path / "test_report_with_plot.pdf")
    b64_plot = create_dummy_base64_image()

    output_path = generate_report(sample_analysis_result, bode_plot=b64_plot, output_path=pdf_path)

    assert os.path.exists(output_path)
    assert os.path.getsize(output_path) > 0

    reader, _ = _extract_pdf_text(output_path)
    assert len(reader.pages) == 2
    # Check A4 portrait dimensions (~595 x 842 pt)
    box = reader.pages[0].mediabox
    assert float(box.width) == pytest.approx(595.28, abs=1.0)
    assert float(box.height) == pytest.approx(841.89, abs=1.0)

    total_images = sum(len(page.images) for page in reader.pages)
    assert total_images >= 1


def test_generate_report_canonical_glossary_labels_and_composite_score(tmp_path, sample_analysis_result):
    """Verifies canonical GLOSSARY.md terminology and absence of retired legacy strings."""
    pdf_path = str(tmp_path / "test_report_content.pdf")
    b64_plot = create_dummy_base64_image()

    generate_report(sample_analysis_result, bode_plot=b64_plot, output_path=pdf_path)

    reader, all_text = _extract_pdf_text(pdf_path)
    assert len(reader.pages) == 2
    assert "SFRA Diagnostic Report" in all_text
    assert "COMPOSITE SCORE" in all_text or "Composite Score" in all_text
    assert "79.4" in all_text
    assert "Low Frequency (LF)" in all_text
    assert "Medium Frequency (MF)" in all_text
    assert "High Frequency (HF)" in all_text
    assert "0.9950" in all_text
    assert "4.56" in all_text
    assert "Dissolved Gas Analysis" in all_text
    assert "Recommended Action" in all_text
    assert "Canonical Reference Sweep" in all_text or "CANONICAL REF." in all_text
    assert "ENGINEERING REVIEW & SIGN-OFF" in all_text

    # Retired legacy drift terms must not appear in rendered PDF text
    assert "Health Integrity Score" not in all_text
    assert "High (Insulation)" not in all_text


def test_generate_report_handles_insufficient_data_without_critical_contradiction(tmp_path):
    """Insufficient Data with 0.0 score must never claim 'Critical Fault Condition'."""
    pdf_path = str(tmp_path / "test_insufficient.pdf")
    result = {
        "status": "Insufficient Data",
        "severity": "Unknown",
        "fault_type": "Analysis Pending",
        "correlation": 0.0,
        "shift": 0.0,
        "confidence": 0.0,
        "composite_score": 0.0,
        "per_band": {
            "Low (Core)": {"range": "< 2 kHz", "ccf": None, "max_dev": None, "status": "Insufficient Data"},
            "Mid (Winding)": {"range": "2 - 100 kHz", "ccf": None, "max_dev": None, "status": "Insufficient Data"},
            "High (Insulation)": {"range": "> 100 kHz", "ccf": None, "max_dev": None, "status": "Insufficient Data"},
        },
        "warnings": [
            {
                "code": "partial_subband_coverage",
                "message": "Insufficient data in 3 diagnostic sub-band(s): Low (Core), Mid (Winding), High (Insulation).",
            }
        ],
        "recommendation": "Insufficient data points across all bands. Please perform a higher-resolution sweep.",
        "transformer_id": "TX-INSUFF",
    }

    output_path = generate_report(result, output_path=pdf_path)
    assert os.path.exists(output_path)

    reader, all_text = _extract_pdf_text(output_path)
    assert len(reader.pages) == 2
    assert "Insufficient Data" in all_text
    assert "Critical Fault Condition" not in all_text
    assert "High (Insulation)" not in all_text
    assert "High Frequency (HF)" in all_text
    assert "Low Frequency (LF)" in all_text
    assert "Medium Frequency (MF)" in all_text
    assert "partial_subband_coverage" in all_text
    # Absent optional metadata must be honestly marked, never fabricated
    assert "HV to LV Transfer Function" not in all_text
    assert "Not recorded" in all_text


def test_generate_report_never_fabricates_asset_or_winding_defaults(tmp_path):
    """When asset ID and winding type are omitted, report renders honest placeholders."""
    pdf_path = str(tmp_path / "test_missing_meta.pdf")
    result = {
        "status": "Healthy",
        "severity": "Low",
        "fault_type": "Healthy",
        "correlation": 0.999,
        "shift": 0.1,
        "confidence": 99.0,
        "composite_score": 99.5,
        "per_band": {},
        "recommendation": "No action required.",
    }
    generate_report(result, output_path=pdf_path)
    _, all_text = _extract_pdf_text(pdf_path)
    assert "TX-ASSET-01" not in all_text
    assert "HV to LV Transfer Function" not in all_text
    assert "Not recorded" in all_text


def test_generate_report_escapes_xml_special_chars(tmp_path, sample_analysis_result):
    """Filenames or asset IDs containing &, <, > must render cleanly without crashing ReportLab."""
    sample_analysis_result["transformer_id"] = "TX-A&B<1>"
    sample_analysis_result["source_filename"] = "sweep_1<raw>&test.csv"
    pdf_path = str(tmp_path / "xml_escape.pdf")

    generate_report(sample_analysis_result, output_path=pdf_path)
    reader, all_text = _extract_pdf_text(pdf_path)
    assert len(reader.pages) == 2
    assert "TX-A&B<1>" in all_text


def test_pipeline_integration_with_report_and_phase_plot(tmp_path):
    """E2E test: run_pipeline -> generate_report yields 2-page PDF with embedded Bode + optional phase."""
    results = run_pipeline(str(PROJECT_ROOT / "data" / "FRA_Mock_Data_001.csv"))
    result = results[0]

    assert "frequencies" in result
    assert "magnitude_healthy" in result
    assert "magnitude_uploaded" in result

    pdf_path = str(tmp_path / "e2e_pipeline_report.pdf")
    output_path = generate_report(result, output_path=pdf_path)

    assert os.path.exists(output_path)
    reader, all_text = _extract_pdf_text(output_path)
    assert len(reader.pages) == 2
    assert "Composite Score" in all_text or "COMPOSITE SCORE" in all_text
    assert "Diagnostic Sub-bands" in all_text
    # FRA_Mock_Data_001.csv includes phase angles, so Page 2 renders Phase Response Trace
    assert "Phase Response Trace" in all_text
    assert sum(len(page.images) for page in reader.pages) >= 2


def test_plotter_style_context_does_not_leak_dark_theme(tmp_path, sample_analysis_result):
    """Calling dark-mode comparison plot before PDF generation must not mutate global rcParams."""
    df_a = pd.DataFrame({"Frequency": np.logspace(1.3, 6, 50), "Magnitude": np.linspace(-20, -60, 50)})
    df_b = pd.DataFrame({"Frequency": np.logspace(1.3, 6, 50), "Magnitude": np.linspace(-21, -59, 50)})

    prev_bg = plt.rcParams["axes.facecolor"]
    generate_comparison_plot(df_a, df_b, theme="dark")
    assert plt.rcParams["axes.facecolor"] == prev_bg

    sample_analysis_result["frequencies"] = df_a["Frequency"].tolist()
    sample_analysis_result["magnitude_healthy"] = df_a["Magnitude"].tolist()
    sample_analysis_result["magnitude_uploaded"] = df_b["Magnitude"].tolist()

    pdf_path = str(tmp_path / "no_dark_leak.pdf")
    generate_report(sample_analysis_result, output_path=pdf_path)
    reader, _ = _extract_pdf_text(pdf_path)
    assert len(reader.pages) == 2
    assert sum(len(page.images) for page in reader.pages) >= 1


def test_generate_report_nested_diagnostic_dict(tmp_path):
    """Verifies that generate_report supports the nested diagnostic dictionary format."""
    pdf_path = str(tmp_path / "nested_report.pdf")
    nested_result = {
        "diagnosis": {
            "status": "Critical",
            "severity": "High",
            "fault_type": "Winding Deformation",
            "composite_score": 42.8,
            "confidence": 91.2,
            "correlation": 0.7123,
            "max_dev": 9.45,
            "recommendation": "Immediate internal winding inspection mandated.",
            "transformer_id": "TX-NESTED-99",
        },
        "per_band": {
            "Low (Core)": {"range": "< 2 kHz", "ccf": 0.991, "max_dev": 0.5, "status": "Healthy"},
            "Mid (Winding)": {"range": "2 - 100 kHz", "ccf": 0.650, "max_dev": 9.45, "status": "Critical"},
            "High (Insulation)": {"range": "> 100 kHz", "ccf": 0.920, "max_dev": 2.1, "status": "Warning"},
        },
    }
    output_path = generate_report(nested_result, output_path=pdf_path)
    assert os.path.exists(output_path)

    reader, all_text = _extract_pdf_text(output_path)
    assert len(reader.pages) == 2
    assert "TX-NESTED-99" in all_text
    assert "Critical" in all_text
    assert "42.8" in all_text
    assert "Winding Deformation" in all_text
    assert "Component-Level Guidance" in all_text
    assert "radial" in all_text.lower()


def test_generate_report_output_buffer_takes_precedence_over_output_path(tmp_path, sample_analysis_result):
    """output_buffer streams PDF bytes in memory and takes precedence over output_path."""
    buf = io.BytesIO()
    unused_path = tmp_path / "should_not_be_created.pdf"
    b64_plot = create_dummy_base64_image()

    returned = generate_report(
        sample_analysis_result,
        bode_plot=b64_plot,
        output_path=str(unused_path),
        output_buffer=buf,
    )

    assert returned is buf
    assert not unused_path.exists()
    assert buf.tell() == 0
    pdf_bytes = buf.read()
    assert pdf_bytes.startswith(b"%PDF-")

    reader, all_text = _extract_pdf_text(io.BytesIO(pdf_bytes))
    assert len(reader.pages) == 2
    assert "COMPOSITE SCORE" in all_text or "Composite Score" in all_text
    assert "79.4" in all_text


def test_generate_report_default_path_is_project_root_relative(tmp_path, monkeypatch, sample_analysis_result):
    """When neither output_buffer nor output_path is supplied, writes to PROJECT_ROOT/reports/report.pdf."""
    import src.report as report_module

    monkeypatch.setattr(report_module, "PROJECT_ROOT", tmp_path)
    output_path = generate_report(sample_analysis_result)

    expected = tmp_path / "reports" / "report.pdf"
    assert Path(output_path) == expected
    assert expected.exists()
    assert expected.stat().st_size > 0
