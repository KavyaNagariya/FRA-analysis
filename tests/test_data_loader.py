import io
from pathlib import Path
import pytest
import pandas as pd
from src.data_loader import (
    MAX_UPLOAD_BYTES,
    ValidationError,
    FRADataIngestor,
    detect_columns,
    load_fra_data,
    load_fra_sweeps,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = PROJECT_ROOT / "tests" / "fixtures"

def test_detect_columns_distinguishes_measurements_and_metadata():
    columns = [
        "Transformer_ID",
        "Winding_Type",
        "Test_Date",
        "Frequency_Hz",
        "Magnitude_dB",
        "Phase_deg"
    ]
    cols_info = detect_columns(columns)
    
    assert cols_info["freq"] == "Frequency_Hz"
    assert cols_info["mag"] == "Magnitude_dB"
    assert cols_info["phase"] == "Phase_deg"
    assert cols_info["metadata"] == ["Transformer_ID", "Winding_Type", "Test_Date"]

def test_detect_columns_no_metadata():
    columns = ["Frequency", "Magnitude"]
    cols_info = detect_columns(columns)
    
    assert cols_info["freq"] == "Frequency"
    assert cols_info["mag"] == "Magnitude"
    assert cols_info["phase"] is None
    assert cols_info["metadata"] == []

def test_load_fra_data_multi_asset_file():
    from src.data_loader import load_fra_data
    sweeps = load_fra_data(str(PROJECT_ROOT / "data" / "FRA_Mock_Data_Large.csv"))
    
    assert isinstance(sweeps, list)
    assert len(sweeps) == 20
    
    first_sweep = sweeps[0]
    assert "metadata" in first_sweep
    assert "data" in first_sweep
    assert first_sweep["metadata"]["Transformer_ID"] == "TR001"
    assert first_sweep["metadata"]["Winding_Type"] == "LV"
    assert len(first_sweep["data"]) == 200
    assert "Frequency" in first_sweep["data"].columns
    assert "Magnitude" in first_sweep["data"].columns
    assert "Phase" in first_sweep["data"].columns

def test_load_fra_data_in_memory_multi_asset():
    from src.data_loader import load_fra_data
    df = pd.DataFrame({
        "Asset_ID": ["A", "A", "B", "B"],
        "Frequency_Hz": [20.0, 50.0, 20.0, 50.0],
        "Magnitude_dB": [-10.0, -12.0, -15.0, -18.0]
    })
    sweeps = load_fra_data(df)
    assert isinstance(sweeps, list)
    assert len(sweeps) == 2
    assert sweeps[0]["metadata"] == {"Asset_ID": "A"}
    assert sweeps[1]["metadata"] == {"Asset_ID": "B"}
    assert len(sweeps[0]["data"]) == 2
    assert list(sweeps[0]["data"]["Frequency"]) == [20.0, 50.0]

def test_detect_columns_winding_phase_is_metadata():
    # Transformer winding phase like "Phase_A" or "Phase_ID" must be metadata, not phase angle
    columns = ["Frequency", "Magnitude", "Phase_ID", "Transformer_ID"]
    cols_info = detect_columns(columns)
    assert cols_info["freq"] == "Frequency"
    assert cols_info["mag"] == "Magnitude"
    assert cols_info["phase"] is None
    assert "Phase_ID" in cols_info["metadata"]

def test_load_fra_data_nan_metadata_preserved():
    from src.data_loader import load_fra_data
    df = pd.DataFrame({
        "Asset_ID": ["A", "A", None, None],
        "Frequency_Hz": [20.0, 50.0, 20.0, 50.0],
        "Magnitude_dB": [-10.0, -12.0, -15.0, -18.0]
    })
    sweeps = load_fra_data(df)
    assert isinstance(sweeps, list)
    assert len(sweeps) == 2
    # Second group with NaN Asset_ID should not be dropped
    assert len(sweeps[0]["data"]) == 2
    assert len(sweeps[1]["data"]) == 2


def test_detect_columns_no_first_two_column_fallback():
    columns = ["Name", "Category", "Value"]
    cols_info = detect_columns(columns)
    assert cols_info["freq"] is None
    assert cols_info["mag"] is None
    assert cols_info["metadata"] == ["Name", "Category", "Value"]


@pytest.mark.parametrize("fixture_name", [
    "non_fra.csv",
    "empty.csv",
    "broken_malformed.csv",
    "zero_numeric.csv",
    "one_point.csv",
])
def test_hard_errors_raise_validation_error(fixture_name):
    path = str(FIXTURES_DIR / fixture_name)
    assert issubclass(ValidationError, ValueError)

    with pytest.raises(ValidationError):
        FRADataIngestor().load(path)
    with pytest.raises(ValidationError):
        load_fra_data(path)
    with pytest.raises(ValidationError):
        load_fra_sweeps(path)


def test_extension_and_size_validation(tmp_path):
    # Unsupported extension on file path
    txt_file = tmp_path / "sweep.txt"
    txt_file.write_text("Frequency_Hz,Magnitude_dB\n20,-10\n50,-12\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_fra_data(str(txt_file))

    # Unsupported extension on named stream
    named_stream = io.BytesIO(b"Frequency_Hz,Magnitude_dB\n20,-10\n50,-12\n")
    named_stream.name = "sweep.xls"
    with pytest.raises(ValidationError):
        load_fra_data(named_stream)

    # Nameless BytesIO skips extension check
    nameless_stream = io.BytesIO(b"Frequency_Hz,Magnitude_dB\n20,-10\n50,-12\n")
    df = load_fra_data(nameless_stream)
    assert len(df) == 2

    # Oversize file path (> 10 MB)
    big_file = tmp_path / "big.csv"
    with open(big_file, "wb") as f:
        f.seek(MAX_UPLOAD_BYTES + 1)
        f.write(b"\n")
    with pytest.raises(ValidationError):
        load_fra_data(str(big_file))

    # Oversize byte stream (> 10 MB), even if seeked past start
    big_stream = io.BytesIO(b"x" * (MAX_UPLOAD_BYTES + 1))
    big_stream.seek(100)
    with pytest.raises(ValidationError):
        load_fra_data(big_stream)

    # Blank stream filename is rejected instead of treated as nameless
    blank_named = io.BytesIO(b"Frequency_Hz,Magnitude_dB\n20,-10\n50,-12\n")
    blank_named.name = "   "
    with pytest.raises(ValidationError):
        load_fra_data(blank_named)

    # Nameless text stream is rejected (only nameless byte streams skip extension check)
    nameless_text = io.StringIO("Frequency_Hz,Magnitude_dB\n20,-10\n50,-12\n")
    with pytest.raises(ValidationError):
        load_fra_data(nameless_text)


def test_all_invalid_multisweep_raises_validation_error():
    df = pd.DataFrame({
        "Asset_ID": ["A", "B", "B"],
        "Frequency_Hz": [20.0, 50.0, 50.0],
        "Magnitude_dB": [-10.0, -12.0, -15.0],
    })
    with pytest.raises(ValidationError):
        load_fra_data(df)


def test_partial_multisweep_skips_invalid_with_warning():
    warnings = []
    sweeps = load_fra_data(
        str(FIXTURES_DIR / "partial_multisweep.csv"),
        return_sweeps=True,
        warnings_out=warnings,
    )
    assert len(sweeps) == 1
    assert sweeps[0]["metadata"]["Transformer_ID"] == "TX-VALID"
    assert len(warnings) == 1
    assert warnings[0]["code"] == "invalid_sweep_skipped"
    assert "TX-INVALID" in warnings[0]["message"]


def test_multisweep_groups_before_dropping_non_numeric_and_dedups_in_upload_order():
    df = pd.DataFrame({
        "Asset_ID": ["VALID", "VALID", "VALID", "EMPTY_NUM", "DUP_ONE", "DUP_ONE"],
        "Frequency_Hz": [100.0, 20.0, 100.0, "bad", 50.0, 50.0],
        "Magnitude_dB": [-10.0, -5.0, -99.0, "row", -12.0, -20.0],
    })
    warnings = []
    sweeps = load_fra_data(df, return_sweeps=True, warnings_out=warnings)

    # EMPTY_NUM (0 valid numeric rows) and DUP_ONE (1 distinct freq post-dedup) both skipped
    assert len(sweeps) == 1
    assert sweeps[0]["metadata"]["Asset_ID"] == "VALID"
    # Raw upload order preserved with keep="first" before sorting
    assert list(sweeps[0]["data"]["Frequency"]) == [100.0, 20.0]
    assert list(sweeps[0]["data"]["Magnitude"]) == [-10.0, -5.0]
    assert [w["code"] for w in warnings] == ["invalid_sweep_skipped", "invalid_sweep_skipped"]
    assert any("EMPTY_NUM" in w["message"] for w in warnings)
    assert any("DUP_ONE" in w["message"] for w in warnings)



