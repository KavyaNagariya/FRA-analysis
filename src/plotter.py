import base64
import io
import os
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # Required for non-GUI environments (like Flask)
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
from matplotlib import font_manager
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PLOT_DIR = str(PROJECT_ROOT / "app" / "static" / "plots")
FONT_DIR = PROJECT_ROOT / "src" / "assets" / "fonts"
os.makedirs(PLOT_DIR, exist_ok=True)

# Variant B Swiss Editorial print palette (aligned with app/static/css/theme.css)
INK = "#141413"
INK_SEC = "#52524E"
INK_MUTED = "#76756F"
GRID = "#ECEBE6"
GRID_MAJOR = "#D8D6CE"
BORDER = "#E2E1DC"
MF_SHADE = "#F4F3EE"
SAGE = "#1E6042"
TERRA = "#C45D3E"
OCHRE = "#9C5700"
CRIMSON = "#AD2E24"
CRIMSON_TINT = "#FCECEB"
CRIMSON_BORDER = "#F2C3BF"
PHASE_BLUE = "#3A5F7D"

_FONTS_REGISTERED = False
_SANS_FAMILY = "DejaVu Sans"
_MONO_FAMILY = "DejaVu Sans Mono"


def _ensure_plot_fonts():
    """Registers bundled static OFL fonts once when present, falling back to DejaVu."""
    global _FONTS_REGISTERED, _SANS_FAMILY, _MONO_FAMILY
    if _FONTS_REGISTERED:
        return _SANS_FAMILY, _MONO_FAMILY

    registered_names = set()
    if FONT_DIR.is_dir():
        for ttf_path in sorted(FONT_DIR.glob("*.ttf")):
            try:
                font_manager.fontManager.addfont(str(ttf_path))
                prop = font_manager.FontProperties(fname=str(ttf_path))
                registered_names.add(prop.get_name())
            except Exception:
                continue

    if "IBM Plex Sans" in registered_names:
        _SANS_FAMILY = "IBM Plex Sans"
    if "JetBrains Mono" in registered_names:
        _MONO_FAMILY = "JetBrains Mono"

    _FONTS_REGISTERED = True
    return _SANS_FAMILY, _MONO_FAMILY


def _editorial_style():
    sans, _ = _ensure_plot_fonts()
    return {
        "font.family": sans,
        "axes.facecolor": "#FFFFFF",
        "figure.facecolor": "#FFFFFF",
        "axes.edgecolor": BORDER,
        "axes.linewidth": 0.8,
        "xtick.color": INK_MUTED,
        "ytick.color": INK_MUTED,
        "text.color": INK,
        "axes.labelcolor": INK_SEC,
        "grid.color": GRID,
        "grid.linewidth": 0.65,
    }


def _to_float_array(values):
    if values is None:
        return np.array([], dtype=float)
    out = []
    for v in values:
        if v is None:
            out.append(np.nan)
        else:
            try:
                out.append(float(v))
            except (TypeError, ValueError):
                out.append(np.nan)
    return np.array(out, dtype=float)


def _fmt_hz(val):
    if val >= 1_000_000:
        return f"{val / 1_000_000:.2f} MHz"
    if val >= 1_000:
        return f"{val / 1_000:.1f} kHz"
    return f"{val:.0f} Hz"


def _encode_png(fig, *, dpi=300, facecolor="#FFFFFF", transparent=False, return_bytes=False):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor=facecolor, transparent=transparent)
    plt.close(fig)
    buf.seek(0)
    if return_bytes:
        return buf
    plot_data = base64.b64encode(buf.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{plot_data}"


def _band_xticks(x_max):
    ticks = [20, 100, 1000, 2000, 10000, 100000, 1000000]
    labels = ["20", "100", "1k", "2k", "10k", "100k", "1M"]
    if x_max > 1_200_000:
        ticks.append(2_000_000)
        labels.append("2M")
    return ticks, labels


def _annotate_missing_bands(ax, freqs, values, y_pos, noun="test data"):
    band_defs = [
        (20.0, 2_000.0, 200.0, "< 2 kHz"),
        (2_000.0, 100_000.0, 14_142.0, "2–100 kHz"),
        (100_000.0, 1_000_000.0, 316_227.0, "> 100 kHz"),
    ]
    finite_mask = np.isfinite(freqs) & np.isfinite(values)
    for lo, hi, center, label in band_defs:
        in_band = finite_mask & (freqs >= lo) & (freqs <= hi)
        if np.sum(in_band) < 2:
            ax.text(
                center,
                y_pos,
                f"No {noun}\n{label}",
                ha="center",
                va="center",
                fontsize=6.5,
                color=INK_MUTED,
                style="italic",
                bbox=dict(
                    boxstyle="round,pad=0.25",
                    facecolor="#FBFBF9",
                    edgecolor=BORDER,
                    linewidth=0.6,
                ),
            )


def generate_comparison_plot(data1, data2, theme="dark"):
    """
    Generates an overlay plot and returns it as a base64 PNG data URI.
    Uses plt.style.context so global Matplotlib rcParams are never mutated.
    """
    if theme == "light":
        style_ctx = _editorial_style()
        ref_color = SAGE
        test_color = TERRA
        facecolor = "#FFFFFF"
        transparent = False
    else:
        style_ctx = "dark_background"
        ref_color = "#38bdf8"
        test_color = "#f59e0b"
        facecolor = "none"
        transparent = True

    with plt.style.context(style_ctx):
        fig, ax = plt.subplots(figsize=(10, 4.6))
        if theme == "light":
            fig.patch.set_facecolor("#FFFFFF")
            ax.axvspan(2_000, 100_000, color=MF_SHADE, zorder=0)
            for bx in (2_000, 100_000):
                ax.axvline(bx, color=GRID_MAJOR, linestyle="--", linewidth=0.9, zorder=1)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)

        ax.plot(
            data1["Frequency"],
            data1["Magnitude"],
            label="Baseline (Reference)",
            color=ref_color,
            linewidth=1.5,
            linestyle="--",
        )
        ax.plot(
            data2["Frequency"],
            data2["Magnitude"],
            label="Test Measurement",
            color=test_color,
            linewidth=1.8,
        )
        ax.set_xscale("log")
        ax.set_xlabel("Frequency (Hz)")
        ax.set_ylabel("Magnitude (dB)")
        ax.set_title("Frequency Response Analysis — Comparison")
        ax.legend(frameon=(theme != "light"))
        ax.grid(True, which="major", ls="-", alpha=0.8 if theme == "light" else 0.15)
        fig.tight_layout()

        return _encode_png(
            fig,
            dpi=200 if theme == "light" else 150,
            facecolor=facecolor,
            transparent=transparent,
            return_bytes=False,
        )


def generate_bode_residual_plot(
    frequencies,
    mag_baseline,
    mag_test,
    *,
    baseline_label="Baseline",
    test_label="Test Sweep",
    return_bytes=False,
):
    """
    Renders a stacked Bode Magnitude overlay + unsigned |ΔdB| residual chart
    on a shared logarithmic frequency axis (20 Hz–1 MHz+) under an isolated
    light Variant B Swiss Editorial style at 300 DPI.
    """
    freqs = _to_float_array(frequencies)
    mb = _to_float_array(mag_baseline)
    mt = _to_float_array(mag_test)

    if len(freqs) == 0 or (not np.any(np.isfinite(mb)) and not np.any(np.isfinite(mt))):
        return None

    pos_freqs = freqs[np.isfinite(freqs) & (freqs > 0)]
    if len(pos_freqs) == 0:
        return None

    x_min = 20.0
    x_max = max(1_000_000.0, float(np.nanmax(pos_freqs)))
    valid = np.isfinite(freqs) & (freqs > 0) & np.isfinite(mb) & np.isfinite(mt)
    abs_delta = np.where(valid, np.abs(mt - mb), np.nan)

    has_overlap = bool(np.any(valid))
    peak_idx = int(np.nanargmax(abs_delta)) if has_overlap else None
    peak_freq = float(freqs[peak_idx]) if peak_idx is not None else None
    peak_db = float(abs_delta[peak_idx]) if peak_idx is not None else None

    _, mono_family = _ensure_plot_fonts()

    with plt.style.context(_editorial_style()):
        fig, (ax1, ax2) = plt.subplots(
            2,
            1,
            figsize=(7.15, 3.72),
            sharex=True,
            gridspec_kw={"height_ratios": [2.42, 1.0], "hspace": 0.14},
        )
        fig.patch.set_facecolor("#FFFFFF")

        for ax in (ax1, ax2):
            ax.axvspan(2_000, 100_000, color=MF_SHADE, zorder=0)
            for bx in (2_000, 100_000):
                ax.axvline(bx, color=GRID_MAJOR, linestyle="--", linewidth=0.9, zorder=1)
            ax.set_xscale("log")
            ax.set_xlim(x_min, x_max)
            ax.grid(True, which="major", axis="both", color=GRID, linewidth=0.65, zorder=0)
            ax.grid(True, which="minor", axis="x", color="#F3F2EE", linewidth=0.4, zorder=0)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)

        finite_mags = np.concatenate([mb[np.isfinite(mb)], mt[np.isfinite(mt)]])
        y_min = float(np.min(finite_mags))
        y_max = float(np.max(finite_mags))
        span = y_max - y_min
        if span < 1e-3:
            pad = 10.0
            ax1.set_ylim(y_min - pad, y_max + pad * 1.4)
            label_y = y_max + pad * 0.9
            mid_y = y_min
        else:
            pad = span * 0.16
            ax1.set_ylim(y_min - pad * 0.65, y_max + pad * 1.1)
            label_y = y_max + pad * 0.55
            mid_y = (y_min + y_max) / 2.0

        for label, xpos in [
            ("LF  < 2 kHz", 200.0),
            ("MF  2–100 kHz", 14_142.0),
            ("HF  > 100 kHz", 316_227.0),
        ]:
            ax1.text(
                xpos,
                label_y,
                label,
                ha="center",
                va="center",
                fontsize=7.0,
                fontweight=600,
                color=INK_MUTED,
                family=mono_family,
            )

        handles = []
        if np.any(np.isfinite(mb)):
            (l1,) = ax1.plot(
                freqs,
                mb,
                color=SAGE,
                linestyle="--",
                linewidth=1.4,
                label=baseline_label,
                zorder=3,
            )
            handles.append(l1)
        if np.any(np.isfinite(mt)):
            (l2,) = ax1.plot(
                freqs,
                mt,
                color=TERRA,
                linestyle="-",
                linewidth=1.7,
                label=test_label,
                zorder=4,
            )
            handles.append(l2)

        _annotate_missing_bands(ax1, freqs, mt, mid_y, noun="test data")

        if has_overlap and peak_db is not None and peak_db >= 0.05:
            ax1.plot(
                [peak_freq, peak_freq],
                [mb[peak_idx], mt[peak_idx]],
                color=CRIMSON,
                linewidth=1.0,
                linestyle=":",
                zorder=5,
            )
            ax1.scatter(
                [peak_freq],
                [mt[peak_idx]],
                color=CRIMSON,
                s=22,
                zorder=6,
                edgecolors="#FFFFFF",
                linewidths=0.7,
            )
            # Place pill cleanly left of peak when peak is in MF/HF, or right when in LF
            y_offset_base = max(span, 20.0) * 0.16
            top_edge = ax1.get_ylim()[1]
            if mt[peak_idx] - y_offset_base < ax1.get_ylim()[0] + 4:
                y_text = mt[peak_idx] + y_offset_base
            elif mt[peak_idx] + y_offset_base > top_edge - 4:
                y_text = mt[peak_idx] - y_offset_base
            else:
                y_text = mt[peak_idx] - y_offset_base
            if peak_freq >= 1_500:
                x_text = max(x_min * 1.4, peak_freq * 0.055)
                ha = "left"
            else:
                x_text = min(x_max * 0.25, peak_freq * 2.6)
                ha = "left"

            ax1.annotate(
                f"Peak Δ {peak_db:.1f} dB @ {_fmt_hz(peak_freq)}",
                xy=(peak_freq, mt[peak_idx]),
                xytext=(x_text, y_text),
                ha=ha,
                fontsize=6.5,
                color=CRIMSON,
                fontweight=600,
                family=mono_family,
                arrowprops=dict(arrowstyle="-", color=CRIMSON, lw=0.75, shrinkA=2, shrinkB=3),
                bbox=dict(
                    boxstyle="round,pad=0.22",
                    facecolor=CRIMSON_TINT,
                    edgecolor=CRIMSON_BORDER,
                    linewidth=0.6,
                ),
                zorder=7,
            )

        ax1.set_ylabel("Magnitude (dB)", fontsize=7.6, fontweight="bold", color=INK_SEC, labelpad=6)
        ax1.tick_params(axis="both", labelsize=6.9, length=2.5, width=0.6)

        if has_overlap:
            ax2.fill_between(
                freqs, 0, np.where(valid, abs_delta, 0), color=OCHRE, alpha=0.14, zorder=2
            )
            (l3,) = ax2.plot(
                freqs,
                abs_delta,
                color=OCHRE,
                linewidth=1.25,
                label="|ΔdB| Absolute Residual",
                zorder=3,
            )
            handles.append(l3)
            if peak_db is not None and peak_db >= 0.05:
                ax2.scatter([peak_freq], [peak_db], color=CRIMSON, s=18, zorder=5)
            else:
                ax2.text(
                    14_142.0,
                    3.0,
                    "Identical response (max |ΔdB| < 0.05 dB)",
                    ha="center",
                    va="center",
                    fontsize=6.6,
                    color=SAGE,
                    family=mono_family,
                )
            ax2.set_ylim(0, max(peak_db * 1.18 if peak_db is not None else 0.0, 6.0))
        else:
            ax2.set_ylim(0, 6.0)
            ax2.text(
                14_142.0,
                3.0,
                "No overlapping baseline & test points",
                ha="center",
                va="center",
                fontsize=6.8,
                color=INK_MUTED,
                style="italic",
            )

        ax2.set_ylabel("|ΔdB| (dB)", fontsize=7.6, fontweight="bold", color=INK_SEC, labelpad=6)
        ax2.set_xlabel(
            "Frequency (Hz, logarithmic scale)",
            fontsize=7.6,
            fontweight="bold",
            color=INK_SEC,
            labelpad=5,
        )
        ax2.tick_params(axis="both", labelsize=6.9, length=2.5, width=0.6)

        ticks, tick_labels = _band_xticks(x_max)
        ax2.set_xticks(ticks)
        ax2.set_xticklabels(tick_labels)
        ax2.xaxis.set_minor_formatter(ticker.NullFormatter())

        if handles:
            fig.legend(
                handles=handles,
                loc="upper center",
                bbox_to_anchor=(0.53, 1.005),
                ncol=len(handles),
                frameon=False,
                fontsize=7.2,
                handlelength=2.2,
                columnspacing=1.6,
            )

        fig.subplots_adjust(left=0.095, right=0.985, top=0.905, bottom=0.125)
        return _encode_png(fig, dpi=300, facecolor="#FFFFFF", return_bytes=return_bytes)


def generate_phase_plot(
    test_freqs,
    test_phases,
    base_freqs=None,
    base_phases=None,
    *,
    test_label="Test Sweep Phase (deg)",
    baseline_label="Baseline Phase (deg)",
    return_bytes=False,
):
    """
    Renders a native Phase Response plot under an isolated light Swiss Editorial style.
    Overlays baseline phase ONLY when the baseline sweep genuinely contains phase data.
    Returns None when the test sweep has fewer than 2 valid phase points.
    """
    tf = _to_float_array(test_freqs)
    tp = _to_float_array(test_phases)
    t_mask = np.isfinite(tf) & (tf > 0) & np.isfinite(tp)
    if np.sum(t_mask) < 2:
        return None

    order = np.argsort(tf[t_mask])
    tf_valid = tf[t_mask][order]
    tp_valid = tp[t_mask][order]

    bf_valid = None
    bp_valid = None
    if base_freqs is not None and base_phases is not None:
        bf = _to_float_array(base_freqs)
        bp = _to_float_array(base_phases)
        b_mask = np.isfinite(bf) & (bf > 0) & np.isfinite(bp)
        if np.sum(b_mask) >= 2:
            b_order = np.argsort(bf[b_mask])
            bf_valid = bf[b_mask][b_order]
            bp_valid = bp[b_mask][b_order]

    x_max = max(
        1_000_000.0,
        float(np.max(tf_valid)),
        float(np.max(bf_valid)) if bf_valid is not None else 0.0,
    )

    with plt.style.context(_editorial_style()):
        fig, ax = plt.subplots(figsize=(7.15, 1.62))
        fig.patch.set_facecolor("#FFFFFF")
        ax.axvspan(2_000, 100_000, color=MF_SHADE, zorder=0)
        for bx in (2_000, 100_000):
            ax.axvline(bx, color=GRID_MAJOR, linestyle="--", linewidth=0.9, zorder=1)
        ax.axhline(0, color=GRID_MAJOR, linewidth=0.8, zorder=1)
        ax.set_xscale("log")
        ax.set_xlim(20.0, x_max)
        ax.grid(True, which="major", axis="both", color=GRID, linewidth=0.65, zorder=0)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

        if bf_valid is not None:
            ax.plot(
                bf_valid,
                bp_valid,
                color=SAGE,
                linestyle="--",
                linewidth=1.2,
                label=baseline_label,
                zorder=2,
            )
            legend_label = test_label
        else:
            legend_label = f"{test_label} · Baseline phase not recorded"

        ax.plot(tf_valid, tp_valid, color=PHASE_BLUE, linewidth=1.35, label=legend_label, zorder=3)

        all_p = tp_valid if bp_valid is None else np.concatenate([tp_valid, bp_valid])
        mid_y = (float(np.min(all_p)) + float(np.max(all_p))) / 2.0
        _annotate_missing_bands(ax, tf_valid, tp_valid, mid_y, noun="phase data")

        ax.set_ylabel("Phase (°)", fontsize=7.5, fontweight="bold", color=INK_SEC, labelpad=6)
        ax.set_xlabel(
            "Frequency (Hz, logarithmic scale)",
            fontsize=7.4,
            fontweight="bold",
            color=INK_SEC,
            labelpad=4,
        )
        ticks, tick_labels = _band_xticks(x_max)
        ax.set_xticks(ticks)
        ax.set_xticklabels(tick_labels)
        ax.xaxis.set_minor_formatter(ticker.NullFormatter())
        ax.tick_params(axis="both", labelsize=6.9, length=2.5, width=0.6)
        ax.legend(
            loc="upper center",
            bbox_to_anchor=(0.5, 1.2),
            ncol=2 if bf_valid is not None else 1,
            frameon=False,
            fontsize=7.0,
            handlelength=2.2,
        )

        fig.subplots_adjust(left=0.095, right=0.985, top=0.81, bottom=0.265)
        return _encode_png(fig, dpi=300, facecolor="#FFFFFF", return_bytes=return_bytes)


def save_fra_plot(data, filename="latest_plot.png"):
    """Saves a single FRA curve plot to the static folder."""
    with plt.style.context(_editorial_style()):
        fig, ax = plt.subplots(figsize=(8, 4))
        ax.plot(data["Frequency"], data["Magnitude"], color=TERRA, linewidth=1.6)
        ax.set_xscale("log")
        ax.grid(True)
        save_path = os.path.join(PLOT_DIR, filename)
        fig.savefig(save_path, dpi=150, facecolor="#FFFFFF")
        plt.close(fig)
    return save_path
