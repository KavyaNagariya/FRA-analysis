from pathlib import Path
import pytest
import pandas as pd
from src.pipeline import run_pipeline, PipelineResult

PROJECT_ROOT = Path(__file__).resolve().parent.parent

def test_pipeline_single_sweep():
    # Single-sweep file without explicit metadata columns
    results = run_pipeline(str(PROJECT_ROOT / "data" / "fra_healthy.csv"))
    
    assert "status" in results
    assert "severity" in results
    assert "composite_score" in results
    assert "per_band" in results
    assert 0 <= results["composite_score"] <= 100

def test_pipeline_multi_asset_file():
    # Multi-asset file containing multiple sweeps with metadata
    results = run_pipeline(str(PROJECT_ROOT / "data" / "FRA_Mock_Data_Large.csv"))
    
    assert isinstance(results, list)
    assert len(results) == 20
    
    for r in results:
        assert isinstance(r, dict)
        assert "status" in r
        assert "severity" in r
        assert "composite_score" in r
        assert "metadata" in r
        assert "Transformer_ID" in r["metadata"]
        assert 0 <= r["composite_score"] <= 100

    # Ensure assets are separated and not blended
    transformer_ids = [r["metadata"]["Transformer_ID"] for r in results]
    assert len(set(transformer_ids)) == 20
    assert "TR001" in transformer_ids
    assert "TR020" in transformer_ids

def test_pipeline_in_memory_multi_asset():
    df = pd.DataFrame({
        "Asset_ID": ["Asset_1"] * 50 + ["Asset_2"] * 50,
        "Frequency_Hz": list(pd.Series(range(20, 1020, 20)).astype(float)) * 2,
        "Magnitude_dB": [-10.0 - (i % 5) for i in range(100)]
    })
    results = run_pipeline(df)
    assert isinstance(results, list)
    assert len(results) == 2
    assert results[0]["metadata"]["Asset_ID"] == "Asset_1"
    assert results[1]["metadata"]["Asset_ID"] == "Asset_2"


def test_preprocess_sweep_warnings_and_backwards_compat():
    from src.preprocessor import preprocess_sweep, clean_data

    # Deduplicate in upload order (keep="first") before stable sorting
    unsorted_dups = pd.DataFrame({
        "Frequency": [100.0, 20.0, 100.0, 50.0],
        "Magnitude": [-10.0, -5.0, -99.0, -7.0],
    })
    cleaned = clean_data(unsorted_dups)
    assert list(cleaned["Frequency"]) == [20.0, 50.0, 100.0]
    assert list(cleaned["Magnitude"]) == [-5.0, -7.0, -10.0]

    # Backwards compatible without warnings_out
    prep_compat = preprocess_sweep(unsorted_dups)
    assert isinstance(prep_compat, pd.DataFrame)
    assert len(prep_compat) == 500

    # 3-point sweep: sparse_sweep + smoothing_skipped + linear_interpolation_fallback
    w3 = []
    df_3 = pd.DataFrame({"Frequency": [20.0, 1000.0, 100000.0], "Magnitude": [-40.0, -35.0, -50.0]})
    preprocess_sweep(df_3, warnings_out=w3)
    codes_3 = {w["code"] for w in w3}
    assert codes_3 == {"sparse_sweep", "smoothing_skipped", "linear_interpolation_fallback"}

    # 9-point sweep: sparse_sweep + smoothing_skipped (no linear fallback)
    w9 = []
    df_9 = pd.DataFrame({
        "Frequency": [20.0, 50.0, 100.0, 200.0, 500.0, 1000.0, 2000.0, 5000.0, 10000.0],
        "Magnitude": [-10.0, -12.0, -15.0, -18.0, -22.0, -25.0, -28.0, -30.0, -35.0],
    })
    preprocess_sweep(df_9, warnings_out=w9)
    codes_9 = {w["code"] for w in w9}
    assert codes_9 == {"sparse_sweep", "smoothing_skipped"}

    # 11-point sweep: boundary where both sparse_sweep (<12) and smoothing_skipped (<=11) fire
    w11 = []
    df_11 = pd.DataFrame({"Frequency": [float(20 * (i + 1)) for i in range(11)], "Magnitude": [-20.0] * 11})
    preprocess_sweep(df_11, warnings_out=w11)
    assert {w["code"] for w in w11} == {"sparse_sweep", "smoothing_skipped"}

    # 12-point sweep: zero sweep-intrinsic warnings
    w12 = []
    df_12 = pd.DataFrame({"Frequency": [float(20 * (i + 1)) for i in range(12)], "Magnitude": [-20.0] * 12})
    preprocess_sweep(df_12, warnings_out=w12)
    assert w12 == []


def test_pipeline_canonical_healthy_and_faulty_are_warning_free():
    healthy = run_pipeline(str(PROJECT_ROOT / "data" / "fra_healthy.csv"))
    assert healthy["status"] == "Healthy"
    assert healthy["correlation"] == 1.0
    assert healthy["sweep_warnings"] == []
    assert healthy["warnings"] == []
    assert len(healthy["raw_sweep"]["frequencies"]) == 500
    assert len(healthy["raw_sweep"]["magnitudes"]) == 500
    assert healthy["raw_sweep"]["phases"] is None

    faulty = run_pipeline(str(PROJECT_ROOT / "data" / "fra_faulty.csv"))
    assert faulty["status"] in ("Danger", "Critical")
    assert faulty["sweep_warnings"] == []
    assert faulty["warnings"] == []
    assert len(faulty["raw_sweep"]["frequencies"]) == 500


def test_pipeline_100khz_capped_sample_curves_emit_partial_subband_coverage():
    for filename in ("FRA_Mock_Data_001.csv", "FRA_Mock_Data_Large.csv"):
        results = run_pipeline(str(PROJECT_ROOT / "data" / filename))
        assert isinstance(results, list) and len(results) > 0
        for r in results:
            assert any(w["code"] == "partial_subband_coverage" for w in r["warnings"])
            # partial_subband_coverage is run-level only, not sweep-intrinsic
            assert not any(w["code"] == "partial_subband_coverage" for w in r["sweep_warnings"])
            # Optional phase column preserved in raw_sweep
            assert r["raw_sweep"]["phases"] is not None
            assert len(r["raw_sweep"]["phases"]) == len(r["raw_sweep"]["frequencies"])


def test_pipeline_all_three_bands_insufficient_emits_partial_subband_coverage():
    # Completely outside 20 Hz - 1 MHz so all 3 Diagnostic Sub-bands return Insufficient Data
    df = pd.DataFrame({
        "Frequency_Hz": [1.0, 2.0, 3.0, 4.0, 5.0],
        "Magnitude_dB": [-10.0, -11.0, -12.0, -13.0, -14.0],
    })
    res = run_pipeline(df)
    assert all(b["status"] == "Insufficient Data" for b in res["per_band"].values())
    assert any(w["code"] == "partial_subband_coverage" for w in res["warnings"])


def test_pipeline_partial_multisweep_and_baseline_warning_isolation():
    fixtures = PROJECT_ROOT / "tests" / "fixtures"
    # Use a 3-point baseline to confirm baseline warnings do NOT leak into test sweep warnings
    results = run_pipeline(
        str(fixtures / "partial_multisweep.csv"),
        baseline_data=str(fixtures / "sparse_3pt.csv"),
    )
    assert isinstance(results, list)
    assert len(results) == 1
    r = results[0]
    assert r["metadata"]["Transformer_ID"] == "TX-VALID"

    sweep_codes = {w["code"] for w in r["sweep_warnings"]}
    run_codes = {w["code"] for w in r["warnings"]}

    # TX-VALID has 5 points: sparse_sweep + smoothing_skipped, NO linear_interpolation_fallback (from baseline!)
    assert sweep_codes == {"sparse_sweep", "smoothing_skipped"}
    assert "linear_interpolation_fallback" not in run_codes
    assert "invalid_sweep_skipped" in run_codes
    assert "partial_subband_coverage" in run_codes


def test_pipeline_raw_sweep_preserves_native_upload_order_and_dedup():
    df = pd.DataFrame({
        "Frequency_Hz": [1000.0, 20.0, 1000.0, 100.0, 5000.0],
        "Magnitude_dB": [-30.0, -20.0, -99.0, -25.0, -40.0],
        "Phase_deg": [-10.0, -5.0, -99.0, -7.0, -15.0],
    })
    res = run_pipeline(df)
    assert res["raw_sweep"]["frequencies"] == [1000.0, 20.0, 100.0, 5000.0]
    assert res["raw_sweep"]["magnitudes"] == [-30.0, -20.0, -25.0, -40.0]
    assert res["raw_sweep"]["phases"] == [-10.0, -5.0, -7.0, -15.0]


def test_pipeline_raises_validation_error_on_invalid_fixtures():
    from src.data_loader import ValidationError

    fixtures = PROJECT_ROOT / "tests" / "fixtures"
    for name in ("empty.csv", "broken_malformed.csv", "non_fra.csv", "zero_numeric.csv", "one_point.csv"):
        with pytest.raises(ValidationError):
            run_pipeline(str(fixtures / name))


def test_pipeline_sparse_3pt_and_9pt_warning_codes():
    fixtures = PROJECT_ROOT / "tests" / "fixtures"

    res_3 = run_pipeline(str(fixtures / "sparse_3pt.csv"))
    assert {w["code"] for w in res_3["sweep_warnings"]} == {
        "sparse_sweep",
        "smoothing_skipped",
        "linear_interpolation_fallback",
    }
    assert "partial_subband_coverage" in {w["code"] for w in res_3["warnings"]}

    res_9 = run_pipeline(str(fixtures / "sparse_9pt.csv"))
    assert {w["code"] for w in res_9["sweep_warnings"]} == {
        "sparse_sweep",
        "smoothing_skipped",
    }
    assert "partial_subband_coverage" in {w["code"] for w in res_9["warnings"]}
