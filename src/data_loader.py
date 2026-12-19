import io
from pathlib import Path
import pandas as pd
import numpy as np

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class ValidationError(ValueError):
    """Raised when uploaded or loaded FRA data fails strict validation."""

def is_phase_measurement_column(col_name):
    """
    Distinguishes phase angle measurements (e.g. Phase_deg, Phase (deg), Angle)
    from transformer winding phase metadata (e.g. Phase_ID, Phase_A, Test_Phase).
    """
    col_lower = str(col_name).lower()
    metadata_patterns = ["id", "name", "type", "label", "_a", "_b", "_c", "_u", "_v", "_w", "test", "winding"]
    if any(pat in col_lower for pat in metadata_patterns):
        return False
    
    angle_patterns = ["deg", "degree", "angle", "rad"]
    if any(k in col_lower for k in angle_patterns):
        return True
    
    return col_lower in ["phase", "phase_rad"]

def detect_columns(columns):
    freq_keywords = ["freq", "frequency", "hz"]
    mag_keywords = ["mag", "magnitude", "amplitude", "db"]

    cols_info = {
        "freq": None,
        "mag": None,
        "phase": None,
        "metadata": []
    }

    for col in columns:
        col_lower = str(col).lower()
        if any(k in col_lower for k in freq_keywords) and not cols_info["freq"]:
            cols_info["freq"] = col
        elif any(k in col_lower for k in mag_keywords) and not cols_info["mag"]:
            cols_info["mag"] = col
        elif is_phase_measurement_column(col) and not cols_info["phase"]:
            cols_info["phase"] = col
        else:
            cols_info["metadata"].append(col)

    return cols_info


def _get_stream_filename(stream):
    for attr in ("filename", "name"):
        if hasattr(stream, attr):
            val = getattr(stream, attr)
            if val is not None:
                return str(val).strip()
    return None


def _validate_extension(filename):
    ext = Path(filename).suffix.lower() if filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(
            f"Unsupported file type '{ext or 'none'}'. Only .csv and .xlsx files are supported."
        )
    return ext


def _check_size_bytes(size_bytes):
    if size_bytes > MAX_UPLOAD_BYTES:
        max_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
        raise ValidationError(f"File size exceeds the maximum allowed limit of {max_mb} MB.")


def _validate_and_buffer_stream(stream):
    if hasattr(stream, "seek") and hasattr(stream, "tell"):
        pos = stream.tell()
        stream.seek(0, io.SEEK_END)
        total_size = stream.tell()
        stream.seek(pos)
        _check_size_bytes(total_size)
        return stream, pos
    raw = stream.read(MAX_UPLOAD_BYTES + 1)
    if isinstance(raw, str):
        _check_size_bytes(len(raw.encode("utf-8")))
        return io.StringIO(raw), 0
    _check_size_bytes(len(raw))
    return io.BytesIO(raw), 0


def _read_csv_with_fallback(source, reset_pos=None):
    def _reset():
        if reset_pos is not None and hasattr(source, "seek"):
            source.seek(reset_pos)

    try:
        try:
            return pd.read_csv(source, encoding="utf-8")
        except UnicodeDecodeError:
            _reset()
            return pd.read_csv(source, encoding="latin1", sep=None, engine="python")
    except pd.errors.EmptyDataError:
        raise ValidationError("The uploaded file is empty.")
    except pd.errors.ParserError:
        raise ValidationError("Unable to parse CSV file: malformed format.")
    except Exception:
        raise ValidationError("Unable to read CSV file: invalid encoding or malformed format.")


def _read_excel_strict(source):
    try:
        return pd.read_excel(source)
    except ValueError:
        raise ValidationError("Unable to read Excel file: empty or invalid workbook.")
    except Exception:
        raise ValidationError("Unable to read Excel file: corrupted or unreadable format.")


def _load_dataframe(path_or_df):
    if isinstance(path_or_df, pd.DataFrame):
        return path_or_df.copy()

    if hasattr(path_or_df, "read"):
        filename = _get_stream_filename(path_or_df)
        if filename is not None:
            ext = _validate_extension(filename)
        elif isinstance(path_or_df, io.TextIOBase):
            raise ValidationError("Nameless text streams require a .csv or .xlsx filename.")
        else:
            ext = None
        stream, reset_pos = _validate_and_buffer_stream(path_or_df)
        if ext is None and hasattr(stream, "seek"):
            header = stream.read(4)
            stream.seek(reset_pos)
            if header == b"PK\x03\x04":
                ext = ".xlsx"
        if ext == ".xlsx":
            return _read_excel_strict(stream)
        return _read_csv_with_fallback(stream, reset_pos=reset_pos)

    path = Path(path_or_df)
    ext = _validate_extension(str(path))
    if not path.exists() or not path.is_file():
        raise ValidationError(f"File not found: '{path.name}'.")
    try:
        size = path.stat().st_size
    except OSError:
        raise ValidationError(f"Unable to access file: '{path.name}'.")
    _check_size_bytes(size)
    if size == 0:
        raise ValidationError("The uploaded file is empty.")

    if ext == ".xlsx":
        return _read_excel_strict(path)
    return _read_csv_with_fallback(path)


def _clean_sweep_frame(df, meas_cols):
    return (
        df[meas_cols]
        .dropna(subset=["Frequency", "Magnitude"])
        .drop_duplicates(subset="Frequency", keep="first")
        .reset_index(drop=True)
    )


def _format_group_label(meta_dict):
    parts = [f"{k}={v}" for k, v in meta_dict.items()]
    return ", ".join(parts) if parts else "unknown"


class FRADataIngestor:
    def load(self, path_or_df, warnings_out=None):
        """Load and parse the dataset, detecting single vs multi-test."""
        data = _load_dataframe(path_or_df)

        if data.empty or len(data.columns) == 0:
            raise ValidationError("The uploaded file contains no data rows.")

        cols_info = detect_columns(data.columns)

        if not cols_info["freq"] or not cols_info["mag"]:
            raise ValidationError(
                "Could not detect recognizable Frequency and Magnitude columns."
            )

        # Clean numeric data for measurements
        for col_type in ["freq", "mag", "phase"]:
            col = cols_info[col_type]
            if col and col in data.columns:
                data[col] = pd.to_numeric(data[col], errors="coerce")

        # Standardize names
        rename_map = {cols_info["freq"]: "Frequency", cols_info["mag"]: "Magnitude"}
        if cols_info["phase"]:
            rename_map[cols_info["phase"]] = "Phase"
        data = data.rename(columns=rename_map)

        meas_cols = ["Frequency", "Magnitude"] + (["Phase"] if cols_info["phase"] else [])
        metadata_cols = cols_info["metadata"]

        if data.dropna(subset=["Frequency", "Magnitude"]).empty:
            raise ValidationError(
                "The uploaded file contains zero valid numeric frequency/magnitude rows."
            )

        if not metadata_cols:
            clean_data = _clean_sweep_frame(data, meas_cols)
            if len(clean_data) < 2:
                raise ValidationError(
                    "Sweep must contain at least 2 distinct valid numeric frequency points."
                )
            return {
                "type": "single_sweep",
                "data": clean_data,
                "sweeps": [{"metadata": {}, "data": clean_data}],
            }

        sweeps = []
        grouped = data.groupby(metadata_cols, sort=False, dropna=False)
        for name, group in grouped:
            if isinstance(name, tuple):
                meta_dict = dict(zip(metadata_cols, name))
            else:
                meta_dict = {metadata_cols[0]: name}

            clean_group = _clean_sweep_frame(group, meas_cols)
            if len(clean_group) < 2:
                if warnings_out is not None:
                    label = _format_group_label(meta_dict)
                    count = len(clean_group)
                    warnings_out.append({
                        "code": "invalid_sweep_skipped",
                        "message": (
                            f"Skipped sweep ({label}): only {count} distinct valid numeric "
                            f"point(s) found (minimum 2 required)."
                        ),
                    })
                continue

            sweeps.append({
                "metadata": meta_dict,
                "data": clean_group,
            })

        if not sweeps:
            raise ValidationError(
                "No valid sweeps found. Each sweep requires at least 2 distinct valid numeric frequency points."
            )

        return {
            "type": "multi_sweep",
            "metadata_columns": metadata_cols,
            "sweeps": sweeps,
        }


def load_fra_data(path_or_df, return_sweeps=False, warnings_out=None):
    """
    Loads FRA data from a file path or DataFrame.
    If the data contains metadata columns, returns a list of sweep dictionaries
    with 'metadata' and 'data'.
    If the data is a single sweep without metadata, returns a DataFrame
    (or a list of sweep dicts if return_sweeps=True).
    """
    ingestor = FRADataIngestor()
    result = ingestor.load(path_or_df, warnings_out=warnings_out)

    if result["type"] == "multi_sweep" or return_sweeps:
        return result["sweeps"]
    return result["data"]


def load_fra_sweeps(path_or_df, warnings_out=None):
    """Convenience helper to always return a list of sweep dicts."""
    ingestor = FRADataIngestor()
    result = ingestor.load(path_or_df, warnings_out=warnings_out)
    return result["sweeps"]