import base64
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import re
from xml.sax.saxutils import escape as xml_escape

import numpy as np
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    Image,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = PROJECT_ROOT / "src" / "assets" / "fonts"

# ─────────────────────────────────────────────
# Variant B Swiss Editorial print palette
# ─────────────────────────────────────────────
C_WHITE = colors.HexColor("#FFFFFF")
C_CANVAS = colors.HexColor("#F7F7F5")
C_CANVAS_SUB = colors.HexColor("#F1F0EC")
C_INSET = colors.HexColor("#FBFBF9")
C_BORDER = colors.HexColor("#E2E1DC")
C_BORDER_MED = colors.HexColor("#C9C7BE")
C_BORDER_SOFT = colors.HexColor("#ECEBE6")
C_INK = colors.HexColor("#141413")
C_INK_SEC = colors.HexColor("#52524E")
C_INK_MUTED = colors.HexColor("#76756F")

C_TERRA = colors.HexColor("#C45D3E")
C_TERRA_TINT = colors.HexColor("#FBF0EC")
C_TERRA_BORDER = colors.HexColor("#EAC0B2")

C_SAGE = colors.HexColor("#1E6042")
C_SAGE_TINT = colors.HexColor("#EAF3EE")
C_SAGE_BORDER = colors.HexColor("#C4DFD0")

C_OCHRE = colors.HexColor("#9C5700")
C_OCHRE_TINT = colors.HexColor("#FBF3E4")
C_OCHRE_BORDER = colors.HexColor("#EDD4A6")

C_CRIMSON = colors.HexColor("#AD2E24")
C_CRIMSON_TINT = colors.HexColor("#FCECEB")
C_CRIMSON_BORDER = colors.HexColor("#F2C3BF")

PAGE_W, PAGE_H = A4
MARGIN_X = 34.0
CONTENT_W = PAGE_W - 2 * MARGIN_X  # 527.28 pt
P1_TOP = 26.0
P1_BOTTOM = 32.0
P2_TOP = 40.0
P2_BOTTOM = 122.0  # Reserves clean fixed space for Sign-Off + Digital Audit + Footer

STATUS_META = {
    "healthy": {
        "label": "Healthy",
        "chip": "HEALTHY",
        "color": C_SAGE,
        "tint": C_SAGE_TINT,
        "border": C_SAGE_BORDER,
        "severity_default": "Low",
        "protocol_title": "Routine Protocol (Healthy / Low Severity)",
        "protocol_body": (
            "Frequency response aligns with the reference signature across all evaluated "
            "diagnostic sub-bands. No mechanical deformation or abnormal winding shift is "
            "indicated. Continue standard maintenance monitoring interval."
        ),
    },
    "warning": {
        "label": "Warning",
        "chip": "WARNING",
        "color": C_OCHRE,
        "tint": C_OCHRE_TINT,
        "border": C_OCHRE_BORDER,
        "severity_default": "Medium",
        "protocol_title": "Targeted Protocol (Warning / Medium Severity)",
        "protocol_body": (
            "Moderate deviations observed relative to the reference curve. Schedule oil "
            "sampling for Dissolved Gas Analysis (DGA) within 30 days and re-acquire SFRA "
            "at the next planned outage to track progression."
        ),
    },
    "danger": {
        "label": "Danger",
        "chip": "DANGER",
        "color": C_TERRA,
        "tint": C_TERRA_TINT,
        "border": C_TERRA_BORDER,
        "severity_default": "High",
        "protocol_title": "Elevated Protocol (Danger / High Severity)",
        "protocol_body": (
            "Substantial frequency response deviations detected relative to the reference "
            "curve. Perform DC winding resistance, excitation current, leakage reactance, "
            "and Dissolved Gas Analysis (DGA). Assess internal inspection before heavy loading."
        ),
    },
    "critical": {
        "label": "Critical",
        "chip": "CRITICAL",
        "color": C_CRIMSON,
        "tint": C_CRIMSON_TINT,
        "border": C_CRIMSON_BORDER,
        "severity_default": "High",
        "protocol_title": "Mandatory Protocol (Critical / High Severity)",
        "protocol_body": (
            "Significant frequency response deviations detected relative to the reference "
            "curve. Immediately evaluate de-energization if asset is in service. Perform "
            "DC winding resistance, excitation current, leakage reactance, and Dissolved Gas "
            "Analysis (DGA). Authorize internal tank inspection to confirm mechanical winding "
            "or core displacement before re-energization."
        ),
    },
    "insufficient": {
        "label": "Insufficient Data",
        "chip": "INSUFF. DATA",
        "color": C_INK_SEC,
        "tint": C_CANVAS_SUB,
        "border": C_BORDER_MED,
        "severity_default": "Unknown",
        "protocol_title": "Re-Acquisition Protocol (Insufficient Data)",
        "protocol_body": (
            "Fewer than 10 valid data points are available in one or more IEEE C57.149 "
            "diagnostic sub-bands. The current sweep cannot establish a valid diagnostic "
            "baseline comparison. Re-acquire a full 20 Hz–1 MHz SFRA sweep."
        ),
    },
}

LEGACY_BAND_TEXT_REPLACEMENTS = [
    ("High (Insulation)", "High Frequency (HF)"),
    ("Mid (Winding)", "Medium Frequency (MF)"),
    ("Low (Core)", "Low Frequency (LF)"),
]

# ─────────────────────────────────────────────
# Font registration (bundled OFL -> DejaVu -> Type1)
# ─────────────────────────────────────────────
_FONTS = None


def _register_fonts():
    global _FONTS
    if _FONTS is not None:
        return _FONTS

    names = {
        "serif": "Times-Roman",
        "serif_med": "Times-Bold",
        "serif_semi": "Times-Bold",
        "serif_it": "Times-Italic",
        "sans": "Helvetica",
        "sans_med": "Helvetica-Bold",
        "sans_semi": "Helvetica-Bold",
        "sans_bold": "Helvetica-Bold",
        "sans_it": "Helvetica-Oblique",
        "mono": "Courier",
        "mono_med": "Courier-Bold",
        "mono_semi": "Courier-Bold",
    }

    bundled_map = {
        "serif": "Newsreader-Regular.ttf",
        "serif_med": "Newsreader-Medium.ttf",
        "serif_semi": "Newsreader-SemiBold.ttf",
        "serif_it": "Newsreader-Italic.ttf",
        "sans": "IBMPlexSans-Regular.ttf",
        "sans_med": "IBMPlexSans-Medium.ttf",
        "sans_semi": "IBMPlexSans-SemiBold.ttf",
        "sans_bold": "IBMPlexSans-Bold.ttf",
        "sans_it": "IBMPlexSans-Italic.ttf",
        "mono": "JetBrainsMono-Regular.ttf",
        "mono_med": "JetBrainsMono-Medium.ttf",
        "mono_semi": "JetBrainsMono-SemiBold.ttf",
    }

    def _try_register(alias, path):
        if path.is_file():
            try:
                pdfmetrics.registerFont(TTFont(alias, str(path)))
                return True
            except Exception:
                return False
        return False

    # 1. Bundled static OFL fonts (Newsreader / IBM Plex Sans / JetBrains Mono)
    for key, filename in bundled_map.items():
        alias = f"FRA_{key}"
        if _try_register(alias, FONT_DIR / filename):
            names[key] = alias

    # 2. Graceful fallback to Matplotlib's bundled Unicode DejaVu fonts
    if names["sans"] == "Helvetica" or names["mono"] == "Courier" or names["serif"] == "Times-Roman":
        try:
            import matplotlib

            dv_dir = Path(matplotlib.__file__).resolve().parent / "mpl-data" / "fonts" / "ttf"
            dv_fallbacks = {
                "serif": ("FRA_dv_serif", "DejaVuSerif.ttf"),
                "serif_med": ("FRA_dv_serif_b", "DejaVuSerif-Bold.ttf"),
                "serif_semi": ("FRA_dv_serif_b", "DejaVuSerif-Bold.ttf"),
                "serif_it": ("FRA_dv_serif_i", "DejaVuSerif-Italic.ttf"),
                "sans": ("FRA_dv_sans", "DejaVuSans.ttf"),
                "sans_med": ("FRA_dv_sans_b", "DejaVuSans-Bold.ttf"),
                "sans_semi": ("FRA_dv_sans_b", "DejaVuSans-Bold.ttf"),
                "sans_bold": ("FRA_dv_sans_b", "DejaVuSans-Bold.ttf"),
                "sans_it": ("FRA_dv_sans_i", "DejaVuSans-Oblique.ttf"),
                "mono": ("FRA_dv_mono", "DejaVuSansMono.ttf"),
                "mono_med": ("FRA_dv_mono_b", "DejaVuSansMono-Bold.ttf"),
                "mono_semi": ("FRA_dv_mono_b", "DejaVuSansMono-Bold.ttf"),
            }
            for key, (alias, fname) in dv_fallbacks.items():
                if names[key] in ("Times-Roman", "Times-Bold", "Times-Italic", "Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Courier", "Courier-Bold"):
                    if alias in pdfmetrics.getRegisteredFontNames() or _try_register(alias, dv_dir / fname):
                        names[key] = alias
        except Exception:
            pass

    # Register families so <b>/<i> inside Paragraphs render the real font weights
    pdfmetrics.registerFontFamily(
        names["sans"],
        normal=names["sans"],
        bold=names["sans_bold"],
        italic=names["sans_it"],
        boldItalic=names["sans_bold"],
    )
    pdfmetrics.registerFontFamily(
        names["serif"],
        normal=names["serif"],
        bold=names["serif_semi"],
        italic=names["serif_it"],
        boldItalic=names["serif_semi"],
    )
    pdfmetrics.registerFontFamily(
        names["mono"],
        normal=names["mono"],
        bold=names["mono_semi"],
        italic=names["mono"],
        boldItalic=names["mono_semi"],
    )

    _FONTS = names
    return _FONTS


# ─────────────────────────────────────────────
# Formatting & Extraction Helpers
# ─────────────────────────────────────────────
def _esc(value):
    return xml_escape("" if value is None else str(value))


def _clean_text(value):
    if value is None:
        return None
    s = str(value).strip()
    return s if s else None


def _normalize_warning_text(text):
    out = str(text or "")
    for legacy, canonical in LEGACY_BAND_TEXT_REPLACEMENTS:
        out = out.replace(legacy, canonical)
    return out


def _status_key(st):
    st_clean = str(st or "").strip().lower()
    if "critical" in st_clean:
        return "critical"
    if "danger" in st_clean:
        return "danger"
    if "warning" in st_clean:
        return "warning"
    if "healthy" in st_clean:
        return "healthy"
    return "insufficient"


def _status_info(st):
    return STATUS_META[_status_key(st)]


def _fmt_hz(val):
    if val is None:
        return "—"
    try:
        f = float(val)
    except (TypeError, ValueError):
        return "—"
    if not np.isfinite(f):
        return "—"
    if f >= 1_000_000:
        text = f"{f / 1_000_000:.2f}".rstrip("0").rstrip(".")
        return f"{text} MHz"
    if f >= 1_000:
        text = f"{f / 1_000:.1f}".rstrip("0").rstrip(".")
        return f"{text} kHz"
    return f"{f:.0f} Hz"


def _fmt_timestamp(value, fallback="Not recorded"):
    if value is None:
        return fallback
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.strftime("%Y-%m-%d %H:%M UTC")
        return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    text = str(value).strip()
    return text or fallback


def _fmt_date_short(value):
    if value is None:
        return "Not recorded"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if not text:
        return "Not recorded"
    return text


def _decode_bode_plot(bode_plot):
    if not bode_plot:
        return None
    try:
        if isinstance(bode_plot, str):
            if "," in bode_plot:
                bode_plot = bode_plot.split(",", 1)[1]
            img_bytes = base64.b64decode(bode_plot.strip())
        elif isinstance(bode_plot, (bytes, bytearray)):
            img_bytes = bytes(bode_plot)
        elif hasattr(bode_plot, "read"):
            img_bytes = bode_plot.read()
        else:
            return None
        buf = io.BytesIO(img_bytes)
        buf.seek(0)
        return buf
    except Exception:
        return None


def _extract_band_info(per_band, match_tokens, canonical_name, domain_desc, default_range):
    found = None
    if isinstance(per_band, dict):
        for k, v in per_band.items():
            k_lower = str(k).lower()
            if any(token.lower() in k_lower for token in match_tokens):
                found = v if isinstance(v, dict) else {}
                break

    if found is None:
        return {
            "name": canonical_name,
            "domain": domain_desc,
            "range": default_range,
            "ccf": None,
            "max_dev": None,
            "status": "Insufficient Data",
        }

    raw_range = found.get("range") or default_range
    clean_range = re.sub(r"\s*-\s*", "–", str(raw_range))
    ccf = found.get("ccf") if found.get("ccf") is not None else found.get("CCF")
    max_dev = found.get("max_dev") if found.get("max_dev") is not None else found.get("MaxDev_dB")
    return {
        "name": canonical_name,
        "domain": domain_desc,
        "range": clean_range,
        "ccf": float(ccf) if ccf is not None else None,
        "max_dev": float(max_dev) if max_dev is not None else None,
        "status": found.get("status") or "Insufficient Data",
    }


def _compute_peak_info(freqs, mag_b, mag_t):
    if not freqs or not mag_b or not mag_t:
        return None, None, None
    try:
        f = np.array([np.nan if v is None else float(v) for v in freqs], dtype=float)
        mb = np.array([np.nan if v is None else float(v) for v in mag_b], dtype=float)
        mt = np.array([np.nan if v is None else float(v) for v in mag_t], dtype=float)
        valid = np.isfinite(f) & (f > 0) & np.isfinite(mb) & np.isfinite(mt)
        if not np.any(valid):
            return None, None, None
        delta = np.where(valid, np.abs(mt - mb), np.nan)
        idx = int(np.nanargmax(delta))
        pf = float(f[idx])
        pd_val = float(delta[idx])
        if pf < 2_000:
            band = "LF band"
        elif pf <= 100_000:
            band = "MF band"
        else:
            band = "HF band"
        return pf, pd_val, band
    except Exception:
        return None, None, None


def _safe_float(val, default=0.0):
    if val is None:
        return default
    try:
        f = float(val)
        return f if np.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _draw_waveform_mark(canvas, x, y, size=14.0, color=C_TERRA, lw=1.6):
    """Crisp vector SFRA pulse mark matching app/templates/base.html navbar."""
    s = size / 24.0
    pts = [
        (2, 11),
        (6, 11),
        (8.5, 18),
        (12, 6),
        (15, 15),
        (17, 11),
        (22, 11),
    ]
    canvas.saveState()
    canvas.setStrokeColor(color)
    canvas.setLineWidth(lw)
    canvas.setLineCap(1)
    canvas.setLineJoin(1)
    p = canvas.beginPath()
    p.moveTo(x + pts[0][0] * s, y + pts[0][1] * s)
    for px, py in pts[1:]:
        p.lineTo(x + px * s, y + py * s)
    canvas.drawPath(p, stroke=1, fill=0)
    canvas.restoreState()


def _draw_warning_triangle(canvas, x, y, size=8.5, color=C_OCHRE):
    canvas.saveState()
    canvas.setStrokeColor(color)
    canvas.setFillColor(color)
    canvas.setLineWidth(0.95)
    canvas.setLineJoin(1)
    p = canvas.beginPath()
    p.moveTo(x + size * 0.5, y + size * 0.92)
    p.lineTo(x + size * 0.05, y + size * 0.08)
    p.lineTo(x + size * 0.95, y + size * 0.08)
    p.close()
    canvas.drawPath(p, stroke=1, fill=0)
    canvas.setLineWidth(0.9)
    canvas.line(x + size * 0.5, y + size * 0.62, x + size * 0.5, y + size * 0.34)
    canvas.circle(x + size * 0.5, y + size * 0.21, 0.45, stroke=0, fill=1)
    canvas.restoreState()


# ─────────────────────────────────────────────
# Custom Swiss Editorial Flowables
# ─────────────────────────────────────────────
class _BrandRow(Flowable):
    def __init__(self, fonts):
        super().__init__()
        self.fonts = fonts
        self.width = 220
        self.height = 16

    def draw(self):
        c = self.canv
        _draw_waveform_mark(c, 0, 1.0, size=14.0, color=C_TERRA, lw=1.65)
        c.setFont(self.fonts["serif_semi"], 11.2)
        c.setFillColor(C_INK)
        brand_text = "FRA Intelligence"
        c.drawString(18.5, 3.8, brand_text)
        tw = pdfmetrics.stringWidth(brand_text, self.fonts["serif_semi"], 11.2)
        bx = 18.5 + tw + 6
        c.setFillColor(C_CANVAS)
        c.setStrokeColor(C_BORDER)
        c.setLineWidth(0.6)
        c.roundRect(bx, 2.2, 22, 10.5, 1.5, stroke=1, fill=1)
        c.setFont(self.fonts["mono_med"], 6.3)
        c.setFillColor(C_INK_MUTED)
        c.drawCentredString(bx + 11, 5.1, "v2.0")


class _StatusBadgeFlowable(Flowable):
    def __init__(self, status_text, fonts, compact=False):
        super().__init__()
        self.info = _status_info(status_text)
        self.fonts = fonts
        self.font_size = 5.9 if compact else 6.3
        self.pad_x = 5.0 if compact else 6.0
        self.pad_y = 2.6 if compact else 3.2
        self.dot = 3.6 if compact else 4.0
        self.gap = 3.5
        tw = pdfmetrics.stringWidth(self.info["chip"], fonts["mono_semi"], self.font_size)
        self.width = self.pad_x * 2 + self.dot + self.gap + tw
        self.height = self.font_size + self.pad_y * 2 + 1.0

    def draw(self):
        c = self.canv
        c.saveState()
        c.setFillColor(self.info["tint"])
        c.setStrokeColor(self.info["border"])
        c.setLineWidth(0.65)
        c.roundRect(0, 0, self.width, self.height, 1.5, stroke=1, fill=1)
        dy = (self.height - self.dot) / 2.0
        c.setFillColor(self.info["color"])
        c.roundRect(self.pad_x, dy, self.dot, self.dot, 0.7, stroke=0, fill=1)
        c.setFont(self.fonts["mono_semi"], self.font_size)
        c.setFillColor(self.info["color"])
        ty = (self.height - self.font_size) / 2.0 + 1.1
        c.drawString(self.pad_x + self.dot + self.gap, ty, self.info["chip"])
        c.restoreState()


class _StatusHeadingFlowable(Flowable):
    """Vector square dot + Newsreader status word + optional severity chip (zero missing glyphs)."""
    def __init__(self, status_info, severity_text, fonts):
        super().__init__()
        self.info = status_info
        self.severity = (severity_text or "").upper()
        self.fonts = fonts
        self.height = 20.0
        self.width = 175.0

    def draw(self):
        c = self.canv
        c.saveState()
        dot_sz = 6.2
        c.setFillColor(self.info["color"])
        c.roundRect(0, 6.2, dot_sz, dot_sz, 1.1, stroke=0, fill=1)
        x = dot_sz + 5.2
        c.setFont(self.fonts["serif_semi"], 15.5)
        c.setFillColor(self.info["color"])
        c.drawString(x, 4.0, self.info["label"])
        tw = pdfmetrics.stringWidth(self.info["label"], self.fonts["serif_semi"], 15.5)
        if self.severity:
            chip_txt = f"{self.severity} SEVERITY"
            cw = pdfmetrics.stringWidth(chip_txt, self.fonts["mono_semi"], 5.5) + 7.5
            cx = x + tw + 6.5
            c.setFillColor(C_WHITE)
            c.setStrokeColor(self.info["border"])
            c.setLineWidth(0.6)
            c.roundRect(cx, 5.2, cw, 9.6, 1.3, stroke=1, fill=1)
            c.setFont(self.fonts["mono_semi"], 5.5)
            c.setFillColor(self.info["color"])
            c.drawString(cx + 3.75, 8.0, chip_txt)
        c.restoreState()


class _CCFBarFlowable(Flowable):
    def __init__(self, ccf, status_text, fonts, bar_w=88.0):
        super().__init__()
        self.ccf = ccf
        self.info = _status_info(status_text)
        self.fonts = fonts
        self.bar_w = bar_w
        self.width = bar_w
        self.height = 18.0

    def draw(self):
        c = self.canv
        c.saveState()
        if self.ccf is None or _status_key(self.info["label"]) == "insufficient":
            c.setFont(self.fonts["mono"], 6.1)
            c.setFillColor(C_INK_MUTED)
            c.drawString(0, 7.0, "< 10 valid points")
            c.restoreState()
            return

        bar_y = 8.5
        bar_h = 4.8
        c.setFillColor(C_CANVAS_SUB)
        c.roundRect(0, bar_y, self.bar_w, bar_h, 0.8, stroke=0, fill=1)

        if self.ccf <= 0:
            fill_w = 2.0
            left_lbl = "≤ 0.0"
        else:
            fill_w = max(2.0, min(1.0, float(self.ccf)) * self.bar_w)
            left_lbl = "0.0"

        c.setFillColor(self.info["color"])
        c.roundRect(0, bar_y, fill_w, bar_h, 0.8, stroke=0, fill=1)

        c.setStrokeColor(C_INK)
        c.setStrokeAlpha(0.35)
        c.setLineWidth(0.55)
        for threshold in (0.80, 0.90, 0.98):
            tx = threshold * self.bar_w
            c.line(tx, bar_y - 1.5, tx, bar_y + bar_h + 1.5)

        c.setStrokeAlpha(1.0)
        c.setFont(self.fonts["mono"], 4.8)
        c.setFillColor(C_INK_MUTED)
        c.drawString(0, 1.5, left_lbl)
        c.drawRightString(0.80 * self.bar_w - 1.5, 1.5, "0.80")
        c.drawRightString(self.bar_w + 1.5, 1.5, "0.98")
        c.restoreState()


class _WarningHeaderFlowable(Flowable):
    def __init__(self, fonts):
        super().__init__()
        self.fonts = fonts
        self.width = CONTENT_W - 24
        self.height = 11.5

    def draw(self):
        c = self.canv
        _draw_warning_triangle(c, 0, 1.5, size=8.0, color=C_OCHRE)
        c.setFont(self.fonts["mono_semi"], 6.6)
        c.setFillColor(C_OCHRE)
        c.drawString(12.0, 2.5, "NON-FATAL QUALITY NOTICE — ANALYSIS COMPLETED WITH CAVEATS")


class _SectionHead(Flowable):
    def __init__(self, num, title, right_text, fonts, width=CONTENT_W):
        super().__init__()
        self.num = num
        self.title = title
        self.right_text = right_text
        self.fonts = fonts
        self.width = width
        self.height = 19.0

    def draw(self):
        c = self.canv
        c.saveState()
        c.setFont(self.fonts["mono_semi"], 7.0)
        c.setFillColor(C_TERRA)
        c.drawString(0, 6.2, self.num)
        nw = pdfmetrics.stringWidth(self.num, self.fonts["mono_semi"], 7.0)
        c.setFont(self.fonts["serif_semi"], 12.2)
        c.setFillColor(C_INK)
        c.drawString(nw + 6.5, 5.4, self.title)
        if self.right_text:
            c.setFont(self.fonts["mono"], 6.2)
            c.setFillColor(C_INK_MUTED)
            c.drawRightString(self.width, 6.2, self.right_text)
        c.setStrokeColor(C_BORDER)
        c.setLineWidth(0.7)
        c.line(0, 1.5, self.width, 1.5)
        c.restoreState()


class _RuleFlowable(Flowable):
    def __init__(self, width=CONTENT_W, color=C_INK, thickness=1.2):
        super().__init__()
        self.width = width
        self.color = color
        self.thickness = thickness
        self.height = thickness

    def draw(self):
        self.canv.saveState()
        self.canv.setStrokeColor(self.color)
        self.canv.setLineWidth(self.thickness)
        self.canv.line(0, self.thickness / 2.0, self.width, self.thickness / 2.0)
        self.canv.restoreState()


# ─────────────────────────────────────────────
# Page chrome (running headers, footers, Page 2 Sign-Off + Audit Strip)
# ─────────────────────────────────────────────
def _draw_footer(canvas, page_num, total_pages, fonts, footer_asset, run_label):
    canvas.saveState()
    y_line = 26.0
    canvas.setStrokeColor(C_BORDER)
    canvas.setLineWidth(0.6)
    canvas.line(MARGIN_X, y_line, PAGE_W - MARGIN_X, y_line)

    canvas.setFont(fonts["mono_semi"], 6.0)
    canvas.setFillColor(C_INK_SEC)
    prefix = "FRA Intelligence"
    canvas.drawString(MARGIN_X, 15.0, prefix)
    pw = pdfmetrics.stringWidth(prefix, fonts["mono_semi"], 6.0)

    canvas.setFont(fonts["mono"], 6.0)
    canvas.setFillColor(C_INK_MUTED)
    suffix = f" · IEEE C57.149-2012 / IEC 60076-18 · Asset {footer_asset}{run_label}"
    canvas.drawString(MARGIN_X + pw, 15.0, suffix)
    canvas.drawRightString(PAGE_W - MARGIN_X, 15.0, f"Page {page_num} of {total_pages}")
    canvas.restoreState()


def _draw_page2_bottom_audit(canvas, fonts, ctx):
    """Anchors Sign-Off & Digital Audit Strip cleanly right above the Page 2 footer."""
    canvas.saveState()
    # Audit strip bottom y=34, height=20 -> top=54
    audit_y = 34.0
    audit_h = 19.0
    canvas.setFillColor(C_CANVAS)
    canvas.setStrokeColor(C_BORDER)
    canvas.setLineWidth(0.6)
    canvas.rect(MARGIN_X, audit_y, CONTENT_W, audit_h, stroke=1, fill=1)

    audit_items = [
        ("Run ID: ", ctx["audit_run"]),
        ("Test Sweep: ", ctx["audit_sweep"]),
        ("Baseline: ", ctx["audit_baseline"]),
        ("Analyzed: ", ctx["audit_analyzed"]),
        ("Built: ", ctx["audit_built"]),
    ]
    x = MARGIN_X + 7.5
    text_y = audit_y + 7.2
    canvas.setFont(fonts["mono"], 5.6)
    for idx, (k, v) in enumerate(audit_items):
        if idx > 0:
            canvas.setFillColor(C_BORDER_MED)
            canvas.drawString(x - 3.5, text_y, "|")
            x += 4.0
        canvas.setFillColor(C_INK_MUTED)
        canvas.drawString(x, text_y, k)
        x += pdfmetrics.stringWidth(k, fonts["mono"], 5.6)
        canvas.setFont(fonts["mono_semi"], 5.6)
        canvas.setFillColor(C_INK)
        canvas.drawString(x, text_y, v)
        x += pdfmetrics.stringWidth(v, fonts["mono_semi"], 5.6) + 10.5
        canvas.setFont(fonts["mono"], 5.6)

    # Sign-off card bottom y=60, height=58 -> top=118
    sig_y = 60.0
    sig_h = 58.0
    canvas.setFillColor(C_WHITE)
    canvas.setStrokeColor(C_BORDER_MED)
    canvas.setLineWidth(0.65)
    canvas.rect(MARGIN_X, sig_y, CONTENT_W, sig_h, stroke=1, fill=1)

    # Header row inside Sign-Off box
    hdr_y = sig_y + sig_h - 12.0
    canvas.setFont(fonts["mono_semi"], 5.9)
    canvas.setFillColor(C_INK_MUTED)
    canvas.drawString(MARGIN_X + 10.0, hdr_y, "ENGINEERING REVIEW & SIGN-OFF")

    opts = ["RETURN TO SERVICE", "FURTHER TESTING", "DE-TANK"]
    canvas.setFont(fonts["mono_med"], 5.6)
    cx = PAGE_W - MARGIN_X - 10.0
    for opt in reversed(opts):
        ow = pdfmetrics.stringWidth(opt, fonts["mono_med"], 5.6)
        cx -= ow
        canvas.setFillColor(C_INK_SEC)
        canvas.drawString(cx, hdr_y, opt)
        box_x = cx - 8.5
        canvas.setStrokeColor(C_BORDER_MED)
        canvas.setLineWidth(0.65)
        canvas.rect(box_x, hdr_y - 0.5, 5.5, 5.5, stroke=1, fill=0)
        cx = box_x - 11.0

    # 4 Ruled signature fields
    fields = [
        ("REVIEWED BY", 1.25),
        ("ROLE / CERTIFICATION", 1.0),
        ("SIGNATURE", 1.25),
        ("DATE", 0.72),
    ]
    total_ratio = sum(r for _, r in fields)
    inner_w = CONTENT_W - 20.0
    gap = 12.0
    avail_w = inner_w - gap * (len(fields) - 1)
    fx = MARGIN_X + 10.0
    line_y = sig_y + 24.0
    for label, ratio in fields:
        fw = avail_w * (ratio / total_ratio)
        canvas.setStrokeColor(C_BORDER_MED)
        canvas.setLineWidth(0.6)
        canvas.line(fx, line_y, fx + fw, line_y)
        canvas.setFont(fonts["mono"], 5.4)
        canvas.setFillColor(C_INK_MUTED)
        canvas.drawString(fx, line_y - 7.5, label)
        fx += fw + gap

    # Field notes dotted baseline
    notes_y = sig_y + 6.5
    canvas.setStrokeColor(C_BORDER)
    canvas.setDash(1.5, 1.5)
    canvas.setLineWidth(0.55)
    canvas.line(MARGIN_X + 10.0, notes_y + 7.5, PAGE_W - MARGIN_X - 10.0, notes_y + 7.5)
    canvas.setDash()
    canvas.setFont(fonts["mono"], 5.4)
    canvas.setFillColor(C_INK_MUTED)
    canvas.drawString(MARGIN_X + 10.0, notes_y, "Field Notes / Work Order Ref.:")

    canvas.restoreState()


def _build_styles(fonts):
    return {
        "title": ParagraphStyle(
            "FRATitle",
            fontName=fonts["serif_med"],
            fontSize=22.5,
            leading=24.5,
            textColor=C_INK,
        ),
        "doc_sub": ParagraphStyle(
            "FRADocSub",
            fontName=fonts["mono"],
            fontSize=6.6,
            leading=9.0,
            textColor=C_INK_MUTED,
        ),
        "run_pill": ParagraphStyle(
            "FRARunPill",
            fontName=fonts["mono_semi"],
            fontSize=7.2,
            leading=9.0,
            textColor=C_TERRA,
            alignment=1,
        ),
        "header_meta": ParagraphStyle(
            "FRAHeaderMeta",
            fontName=fonts["mono"],
            fontSize=6.6,
            leading=10.0,
            textColor=C_INK_SEC,
            alignment=2,
        ),
        "meta_label": ParagraphStyle(
            "FRAMetaLabel",
            fontName=fonts["mono_med"],
            fontSize=5.8,
            leading=7.2,
            textColor=C_INK_MUTED,
        ),
        "meta_val": ParagraphStyle(
            "FRAMetaVal",
            fontName=fonts["sans_semi"],
            fontSize=8.2,
            leading=10.4,
            textColor=C_INK,
        ),
        "meta_val_mono": ParagraphStyle(
            "FRAMetaValMono",
            fontName=fonts["mono_med"],
            fontSize=7.4,
            leading=9.6,
            textColor=C_INK,
        ),
        "meta_val_muted": ParagraphStyle(
            "FRAMetaValMuted",
            fontName=fonts["sans_it"],
            fontSize=8.0,
            leading=10.2,
            textColor=C_INK_MUTED,
        ),
        "kpi_label": ParagraphStyle(
            "FRAKpiLabel",
            fontName=fonts["mono_semi"],
            fontSize=5.8,
            leading=7.5,
            textColor=C_INK_MUTED,
        ),
        "kpi_num": ParagraphStyle(
            "FRAKpiNum",
            fontName=fonts["mono_semi"],
            fontSize=17.5,
            leading=19.5,
            textColor=C_INK,
        ),
        "kpi_note": ParagraphStyle(
            "FRAKpiNote",
            fontName=fonts["mono"],
            fontSize=5.9,
            leading=8.0,
            textColor=C_INK_MUTED,
        ),
        "kpi_sub": ParagraphStyle(
            "FRAKpiSub",
            fontName=fonts["sans"],
            fontSize=7.1,
            leading=9.4,
            textColor=C_INK_SEC,
        ),
        "th": ParagraphStyle(
            "FRATh",
            fontName=fonts["mono_semi"],
            fontSize=6.1,
            leading=8.0,
            textColor=C_INK,
        ),
        "th_r": ParagraphStyle(
            "FRAThR",
            fontName=fonts["mono_semi"],
            fontSize=6.1,
            leading=8.0,
            textColor=C_INK,
            alignment=2,
        ),
        "th_c": ParagraphStyle(
            "FRAThC",
            fontName=fonts["mono_semi"],
            fontSize=6.1,
            leading=8.0,
            textColor=C_INK,
            alignment=1,
        ),
        "band_name": ParagraphStyle(
            "FRABandName",
            fontName=fonts["sans_semi"],
            fontSize=8.0,
            leading=10.0,
            textColor=C_INK,
        ),
        "band_comp": ParagraphStyle(
            "FRABandComp",
            fontName=fonts["sans"],
            fontSize=6.6,
            leading=8.4,
            textColor=C_INK_MUTED,
        ),
        "mono_cell": ParagraphStyle(
            "FRAMonoCell",
            fontName=fonts["mono"],
            fontSize=7.4,
            leading=9.4,
            textColor=C_INK,
        ),
        "mono_cell_r": ParagraphStyle(
            "FRAMonoCellR",
            fontName=fonts["mono"],
            fontSize=7.4,
            leading=9.4,
            textColor=C_INK,
            alignment=2,
        ),
        "caption": ParagraphStyle(
            "FRACaption",
            fontName=fonts["sans"],
            fontSize=6.4,
            leading=8.2,
            textColor=C_INK_MUTED,
        ),
        "caption_r": ParagraphStyle(
            "FRACaptionR",
            fontName=fonts["mono"],
            fontSize=6.2,
            leading=8.0,
            textColor=C_INK_MUTED,
            alignment=2,
        ),
        "exec_label": ParagraphStyle(
            "FRAExecLabel",
            fontName=fonts["mono_semi"],
            fontSize=6.0,
            leading=8.0,
            textColor=C_TERRA,
            spaceAfter=2,
        ),
        "exec_body": ParagraphStyle(
            "FRAExecBody",
            fontName=fonts["sans"],
            fontSize=7.8,
            leading=11.0,
            textColor=C_INK,
        ),
        "warn_item": ParagraphStyle(
            "FRAWarnItem",
            fontName=fonts["sans"],
            fontSize=7.3,
            leading=10.2,
            textColor=C_INK,
        ),
        "rec_lead": ParagraphStyle(
            "FRARecLead",
            fontName=fonts["serif_med"],
            fontSize=11.2,
            leading=14.5,
            textColor=C_INK,
            spaceAfter=4,
        ),
        "rec_proto": ParagraphStyle(
            "FRARecProto",
            fontName=fonts["sans"],
            fontSize=7.4,
            leading=10.8,
            textColor=C_INK_SEC,
        ),
        "guide_body": ParagraphStyle(
            "FRAGuideBody",
            fontName=fonts["sans"],
            fontSize=7.3,
            leading=10.2,
            textColor=C_INK_SEC,
        ),
        "thresh_body": ParagraphStyle(
            "FRAThreshBody",
            fontName=fonts["sans"],
            fontSize=6.9,
            leading=9.0,
            textColor=C_INK_SEC,
        ),
        "method_head": ParagraphStyle(
            "FRAMethodHead",
            fontName=fonts["mono_semi"],
            fontSize=6.0,
            leading=8.0,
            textColor=C_INK,
            spaceAfter=3,
        ),
        "method_body": ParagraphStyle(
            "FRAMethodBody",
            fontName=fonts["sans"],
            fontSize=6.8,
            leading=9.8,
            textColor=C_INK_SEC,
            spaceAfter=3,
        ),
        "method_foot": ParagraphStyle(
            "FRAMethodFoot",
            fontName=fonts["sans"],
            fontSize=6.4,
            leading=9.0,
            textColor=C_INK_MUTED,
        ),
    }


def _band_guidance_text(band_code, band_info, fault_type):
    st_key = _status_key(band_info.get("status"))
    ccf = band_info.get("ccf")
    dev = band_info.get("max_dev")
    stats = ""
    if ccf is not None and dev is not None:
        stats = f" (ρ = {ccf:.4f}, ΔdB = {dev:.2f} dB)"

    is_insulation_ml = "insulation" in str(fault_type or "").lower()

    if st_key == "insufficient":
        if band_code == "LF":
            return (
                "Fewer than 10 valid points below 2 kHz. Core magnetizing inductance and "
                "grounding integrity could not be evaluated. Re-acquire full 20 Hz–1 MHz sweep."
            )
        if band_code == "MF":
            return (
                "Fewer than 10 valid points in 2–100 kHz. Winding geometry and inter-winding "
                "capacitance could not be evaluated. Re-acquire full 20 Hz–1 MHz sweep."
            )
        return (
            "Fewer than 10 valid points above 100 kHz. Terminal leads, tap changers, bushings, "
            "and measurement grounding impedance could not be evaluated. Re-acquire full 20 Hz–1 MHz sweep."
        )

    if st_key in ("critical", "danger"):
        qualifier = "Critical deviation" if st_key == "critical" else "Severe deviation"
        if band_code == "LF":
            return (
                f"{qualifier}{stats}. Suspect laminated core displacement, magnetic circuit "
                "shift, or unintended core grounding. Check core ground current and excitation current."
            )
        if band_code == "MF":
            ins_note = (
                " ML also flags Insulation Degradation; inspect moisture/paper aging alongside mechanical checks."
                if is_insulation_ml
                else ""
            )
            return (
                f"{qualifier}{stats}. Indicates axial collapse, radial buckling, or bulk winding "
                f"deformation. Perform DC winding resistance and short-circuit leakage reactance tests.{ins_note}"
            )
        ins_note = (
            " Combined with the ML Insulation Degradation signature, schedule oil DGA and dielectric power factor testing."
            if is_insulation_ml
            else ""
        )
        return (
            f"{qualifier}{stats}. Suspect loose terminal leads, tap changer contact issues, "
            f"bushing anomalies, or test-setup grounding impedance shifts. Inspect external leads and repeat sweep.{ins_note}"
        )

    if st_key == "warning":
        if band_code == "LF":
            return (
                f"Moderate deviation{stats}. Inspect magnetic circuit grounding, verify remanent "
                "magnetization state, and monitor no-load losses."
            )
        if band_code == "MF":
            return (
                f"Moderate deviation{stats}. Review recent short-circuit or transit shock history "
                "and re-sweep SFRA at the next scheduled outage."
            )
        ins_note = (
            " ML flags Insulation Degradation; include moisture and DGA oil analysis within 30 days."
            if is_insulation_ml
            else " Verify bushing connections, tap changer position, and grounding lead repeatability."
        )
        return f"Moderate deviation{stats}.{ins_note}"

    # Healthy
    if band_code == "LF":
        return f"Within IEEE C57.149 healthy threshold{stats}. Core magnetic circuit and grounding appear stable."
    if band_code == "MF":
        return f"Within IEEE C57.149 healthy threshold{stats}. Winding geometry and coil spacing appear intact."
    return f"Within IEEE C57.149 healthy threshold{stats}. Terminal leads, tap changer, and setup impedances match reference."


def _scaled_image_flowable(img_buf, max_w, max_h):
    """Creates a ReportLab Image preserving exact aspect ratio inside (max_w, max_h)."""
    from PIL import Image as PILImage

    img_buf.seek(0)
    with PILImage.open(img_buf) as im:
        iw, ih = im.size
    if iw <= 0 or ih <= 0:
        return None
    scale = min(max_w / float(iw), max_h / float(ih))
    img_buf.seek(0)
    return Image(img_buf, width=iw * scale, height=ih * scale)


def generate_report(result, bode_plot=None, output_path=None, output_buffer=None):
    """
    Generates an intentional 2-page A4 SFRA Diagnostic Report PDF aligned with
    IEEE C57.149-2012, IEC 60076-18, and the Variant B Swiss Editorial design system.

    Parameters:
    - result (dict): Diagnostic dictionary from align_diagnostic_run, run_pipeline, or advanced_analysis.
    - bode_plot (str | bytes | BinaryIO, optional): Explicit pre-rendered plot override.
    - output_path (str, optional): Output PDF file path. Defaults to PROJECT_ROOT/'reports'/'report.pdf'.
    - output_buffer (BinaryIO, optional): Writable binary stream (takes precedence over output_path).

    Returns:
    - BinaryIO | str: rewound output_buffer if provided, else output PDF file path.
    """
    if output_buffer is not None:
        target = output_buffer
    else:
        if output_path is None:
            output_path = str(PROJECT_ROOT / "reports" / "report.pdf")
        out_dir = os.path.dirname(output_path)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        target = output_path

    fonts = _register_fonts()
    S = _build_styles(fonts)

    # Support both flat and nested diagnostic dictionaries
    diag = result.get("diagnosis", {}) if isinstance(result.get("diagnosis"), dict) else {}
    chart_data = result.get("chart_data", {}) if isinstance(result.get("chart_data"), dict) else {}
    per_band_dict = result.get("per_band") or diag.get("per_band") or {}

    def _pick(*keys):
        for k in keys:
            val = result.get(k)
            if val is not None:
                return val
            if k in diag and diag[k] is not None:
                return diag[k]
        return None

    run_id = _pick("run_id", "id")
    sweep_id = _pick("sweep_id")
    baseline_sweep_id = _pick("baseline_sweep_id")
    asset_id = _clean_text(_pick("transformer_id", "asset_id"))
    asset_display = asset_id if asset_id else "—"

    substation = _clean_text(_pick("substation"))
    voltage_rating = _clean_text(_pick("voltage_rating"))
    power_rating = _clean_text(_pick("power_rating"))
    winding_type = _clean_text(_pick("winding_type"))
    source_filename = _clean_text(_pick("source_filename"))

    # Distinguish explicitly recorded sweep test date from fallback run timestamp
    sweep_test_date = _clean_text(result.get("sweep_test_date"))
    raw_test_date = sweep_test_date or _clean_text(_pick("test_date", "date"))
    test_date_display = _fmt_date_short(raw_test_date) if raw_test_date else "Not recorded"

    created_at = _pick("created_at")
    analyzed_utc = _fmt_timestamp(created_at, fallback="Not recorded")
    generated_now = datetime.now(timezone.utc)
    built_date_utc = generated_now.strftime("%Y-%m-%d UTC")
    built_full_utc = generated_now.strftime("%Y-%m-%d %H:%M UTC")

    baseline_filename = _clean_text(_pick("baseline_source_filename"))
    baseline_is_default = _pick("baseline_is_system_default")
    baseline_label = _clean_text(_pick("baseline_label"))
    if baseline_label is None:
        if baseline_is_default is True:
            baseline_label = "Canonical Reference Sweep"
        elif baseline_is_default is False:
            baseline_label = "Healthy Baseline"

    overall_status = _clean_text(_pick("status")) or "Insufficient Data"
    status_info = _status_info(overall_status)
    severity = _clean_text(_pick("severity")) or status_info["severity_default"]
    composite_score = _safe_float(_pick("composite_score"), 0.0)
    fault_type = _clean_text(_pick("fault_type")) or "Analysis Pending"
    confidence = _safe_float(_pick("confidence"), 0.0)
    corr = _safe_float(_pick("correlation"), 0.0)
    shift = _safe_float(_pick("shift", "max_dev", "max_dev_db"), 0.0)
    primary_rec = _clean_text(_pick("recommendation")) or (
        "No specific recommendation recorded for this diagnostic run."
    )
    warnings_list = result.get("warnings") if isinstance(result.get("warnings"), list) else []

    freqs = result.get("frequencies") or chart_data.get("frequencies")
    mag_h = result.get("magnitude_healthy") or chart_data.get("magnitude_healthy")
    mag_u = result.get("magnitude_uploaded") or chart_data.get("magnitude_uploaded")

    raw_sweep = result.get("raw_sweep") if isinstance(result.get("raw_sweep"), dict) else {}
    native_freqs = result.get("native_frequencies") or raw_sweep.get("frequencies")
    native_phases = result.get("native_phases")
    if native_phases is None:
        native_phases = raw_sweep.get("phases")
    base_native_freqs = result.get("baseline_native_frequencies")
    base_native_phases = result.get("baseline_native_phases")

    native_pt_count = _pick("native_point_count")
    if native_pt_count is None and native_freqs:
        native_pt_count = len(native_freqs)
    native_fmin = _pick("native_freq_min")
    native_fmax = _pick("native_freq_max")
    if native_fmin is None and native_freqs:
        native_fmin = min(native_freqs)
    if native_fmax is None and native_freqs:
        native_fmax = max(native_freqs)

    # Extract sub-bands canonically (still accepting legacy analyzer dict keys)
    band_low = _extract_band_info(
        per_band_dict, ["low", "core", "lf"], "Low Frequency (LF)", "Core magnetizing inductance & grounding", "< 2 kHz"
    )
    band_mid = _extract_band_info(
        per_band_dict, ["mid", "winding", "mf"], "Medium Frequency (MF)", "Winding geometry & capacitance", "2–100 kHz"
    )
    band_high = _extract_band_info(
        per_band_dict, ["high", "insulation", "hf"], "High Frequency (HF)", "Terminal leads, tap changers & grounding", "> 100 kHz"
    )
    bands = [("LF", band_low), ("MF", band_mid), ("HF", band_high)]

    peak_freq, peak_db, peak_band = _compute_peak_info(freqs, mag_h, mag_u)

    # Generate / decode Bode plot
    bode_buf = None
    explicit_bode = bode_plot if bode_plot is not None else None
    if explicit_bode is not None:
        bode_buf = _decode_bode_plot(explicit_bode)
    elif freqs and mag_h and mag_u:
        try:
            from src.plotter import generate_bode_residual_plot

            b_legend = (
                "Baseline (Canonical Ref.)"
                if baseline_is_default is True
                else "Baseline (Healthy Ref.)"
            )
            t_label_parts = [p for p in (asset_id, winding_type) if p]
            t_legend = f"Test Sweep ({' · '.join(t_label_parts)})" if t_label_parts else "Test Sweep"
            bode_buf = generate_bode_residual_plot(
                freqs,
                mag_h,
                mag_u,
                baseline_label=b_legend,
                test_label=t_legend,
                return_bytes=True,
            )
        except Exception:
            bode_buf = None
    elif result.get("bode_plot"):
        bode_buf = _decode_bode_plot(result.get("bode_plot"))

    # Conditional Phase Response plot (Page 2)
    phase_buf = None
    has_phase = False
    if native_freqs and native_phases:
        try:
            from src.plotter import generate_phase_plot

            phase_buf = generate_phase_plot(
                native_freqs,
                native_phases,
                base_freqs=base_native_freqs,
                base_phases=base_native_phases,
                test_label=f"Test Sweep Phase ({asset_display})",
                baseline_label="Baseline Phase (deg)",
                return_bytes=True,
            )
            has_phase = phase_buf is not None
        except Exception:
            phase_buf = None
            has_phase = False

    # Prepare Page 2 canvas context
    run_label = f" (Run #{run_id})" if run_id is not None else ""
    audit_ctx = {
        "audit_run": f"#{run_id}" if run_id is not None else "—",
        "audit_sweep": (
            f"#{sweep_id} ({source_filename[:18] + '…' if source_filename and len(source_filename) > 19 else source_filename})"
            if sweep_id is not None and source_filename
            else (f"#{sweep_id}" if sweep_id is not None else (source_filename[:20] if source_filename else "—"))
        ),
        "audit_baseline": (
            f"#{baseline_sweep_id} ({'Canonical' if baseline_is_default else 'Healthy Ref.'})"
            if baseline_sweep_id is not None
            else (baseline_label or "—")
        ),
        "audit_analyzed": analyzed_utc,
        "audit_built": built_full_utc,
    }

    def _on_page1(canvas, _doc):
        _draw_footer(canvas, 1, 2, fonts, asset_display, run_label)

    def _on_page2(canvas, _doc):
        canvas.saveState()
        # Slim running header
        y_base = PAGE_H - 25.0
        _draw_waveform_mark(canvas, MARGIN_X, y_base - 2.0, size=11.0, color=C_TERRA, lw=1.45)
        canvas.setFont(fonts["mono_semi"], 6.8)
        canvas.setFillColor(C_INK)
        left_lead = "FRA Intelligence"
        canvas.drawString(MARGIN_X + 14.5, y_base, left_lead)
        lw_lead = pdfmetrics.stringWidth(left_lead, fonts["mono_semi"], 6.8)
        canvas.setFont(fonts["mono"], 6.8)
        canvas.setFillColor(C_INK_SEC)
        canvas.drawString(MARGIN_X + 14.5 + lw_lead, y_base, " · SFRA Diagnostic Report")

        # Right side: asset · run · test date
        rx = PAGE_W - MARGIN_X
        right_parts = []
        if test_date_display != "Not recorded":
            right_parts.append(f"Test Date {test_date_display}")
        if run_id is not None:
            right_parts.append(f"Run #{run_id}")
        right_tail = f" · {' · '.join(right_parts)}" if right_parts else ""
        if right_tail:
            tw_tail = pdfmetrics.stringWidth(right_tail, fonts["mono"], 6.8)
            canvas.setFont(fonts["mono"], 6.8)
            canvas.setFillColor(C_INK_SEC)
            canvas.drawRightString(rx, y_base, right_tail)
            rx -= tw_tail
        canvas.setFont(fonts["mono_semi"], 6.8)
        canvas.setFillColor(C_INK)
        canvas.drawRightString(rx, y_base, asset_display)

        canvas.setStrokeColor(C_INK)
        canvas.setLineWidth(0.9)
        canvas.line(MARGIN_X, PAGE_H - 32.0, PAGE_W - MARGIN_X, PAGE_H - 32.0)
        canvas.restoreState()

        _draw_page2_bottom_audit(canvas, fonts, audit_ctx)
        _draw_footer(canvas, 2, 2, fonts, asset_display, run_label)

    # Build 2-page A4 BaseDocTemplate
    doc = BaseDocTemplate(
        target,
        pagesize=A4,
        leftMargin=MARGIN_X,
        rightMargin=MARGIN_X,
        topMargin=P1_TOP,
        bottomMargin=P1_BOTTOM,
        title=f"SFRA Diagnostic Report — {asset_display}",
        author="FRA Intelligence",
    )
    frame_p1 = Frame(
        MARGIN_X, P1_BOTTOM, CONTENT_W, PAGE_H - P1_TOP - P1_BOTTOM,
        leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="p1_frame",
    )
    frame_p2 = Frame(
        MARGIN_X, P2_BOTTOM, CONTENT_W, PAGE_H - P2_TOP - P2_BOTTOM,
        leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="p2_frame",
    )
    doc.addPageTemplates([
        PageTemplate(id="page1", frames=[frame_p1], onPage=_on_page1),
        PageTemplate(id="page2", frames=[frame_p2], onPage=_on_page2),
    ])

    story = []

    # ═══════════════════════════════════════════
    # PAGE 1 — Executive Verdict & Spectral Evidence
    # ═══════════════════════════════════════════

    # 1. Brand & Title Header
    pill_text = f"RUN #{run_id} · {asset_display}" if run_id is not None else f"ASSET · {asset_display}"
    pill_tbl = Table([[Paragraph(_esc(pill_text), S["run_pill"])]], colWidths=[None])
    pill_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), C_TERRA_TINT),
        ("BOX", (0, 0), (-1, -1), 0.7, C_TERRA_BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    pill_wrap = Table([[pill_tbl]], colWidths=[148])
    pill_wrap.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))

    header_left = [
        _BrandRow(fonts),
        Spacer(1, 3),
        Paragraph("SFRA Diagnostic Report", S["title"]),
        Spacer(1, 6),
        Paragraph(
            "SWEEP FREQUENCY RESPONSE ANALYSIS · IEEE STD C57.149-2012 · IEC 60076-18",
            S["doc_sub"],
        ),
    ]
    header_right = [
        pill_wrap,
        Paragraph(
            f"Test Date: {_esc(test_date_display)}<br/>Generated: {_esc(built_date_utc)}",
            S["header_meta"],
        ),
    ]
    hdr_tbl = Table([[header_left, header_right]], colWidths=[CONTENT_W - 150, 150])
    hdr_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LINEBELOW", (0, 0), (-1, -1), 1.35, C_INK),
    ]))
    story.append(hdr_tbl)
    story.append(Spacer(1, 11))

    # 2. Asset & Baseline Provenance Grid (4 cols × 2 rows; honest missing values)
    def _meta_cell(label, value, *, mono=False):
        if value:
            style = S["meta_val_mono"] if mono else S["meta_val"]
            return [Paragraph(label.upper(), S["meta_label"]), Paragraph(_esc(value), style)]
        return [Paragraph(label.upper(), S["meta_label"]), Paragraph("Not recorded", S["meta_val_muted"])]

    vp_str = (
        f"{voltage_rating or '—'} / {power_rating or '—'}"
        if (voltage_rating or power_rating)
        else None
    )
    coverage_str = None
    if native_pt_count is not None and native_fmin is not None and native_fmax is not None:
        coverage_str = f"{int(native_pt_count)} pts · {_fmt_hz(native_fmin)}–{_fmt_hz(native_fmax)}"
    elif native_pt_count is not None:
        coverage_str = f"{int(native_pt_count)} pts"

    if baseline_label or baseline_filename or baseline_sweep_id is not None:
        tag_text = "CANONICAL REF." if baseline_is_default is True else ("HEALTHY BASELINE" if baseline_is_default is False else "BASELINE")
        detail_parts = []
        if baseline_filename:
            detail_parts.append(baseline_filename)
        meta_bits = []
        if baseline_sweep_id is not None:
            meta_bits.append(f"Sweep #{baseline_sweep_id}")
        if baseline_is_default is True:
            meta_bits.append("System Default")
        detail_str = " ".join(detail_parts)
        if meta_bits:
            detail_str = f"{detail_str} ({' · '.join(meta_bits)})".strip()
        ref_cell_content = [
            Paragraph("BASELINE REFERENCE", S["meta_label"]),
            Paragraph(
                f"<font name='{fonts['mono_semi']}' size='5.9' color='{C_SAGE.hexval()}'>"
                f"[{_esc(tag_text)}]</font>&nbsp;&nbsp;"
                f"<font name='{fonts['mono_med']}' size='7.2' color='{C_INK.hexval()}'>"
                f"{_esc(detail_str or 'Recorded')}</font>",
                S["meta_val"],
            ),
        ]
    else:
        ref_cell_content = _meta_cell("Baseline Reference", None)

    prov_data = [
        [
            _meta_cell("Transformer Asset", asset_id, mono=True),
            _meta_cell("Substation", substation),
            [
                Paragraph("VOLTAGE / POWER RATING", S["meta_label"]),
                Paragraph(
                    _esc(vp_str) if vp_str else "— / —",
                    S["meta_val_mono"] if vp_str else S["meta_val_muted"],
                ),
            ],
            _meta_cell("Winding Configuration", winding_type),
        ],
        [
            _meta_cell("Source File", source_filename, mono=True),
            _meta_cell("Native Sweep Coverage", coverage_str, mono=True),
            ref_cell_content,
            "",
        ],
    ]
    cw = CONTENT_W / 4.0
    prov_tbl = Table(prov_data, colWidths=[cw, cw, cw, cw])
    prov_tbl.setStyle(TableStyle([
        ("SPAN", (2, 1), (3, 1)),
        ("BACKGROUND", (0, 0), (-1, -1), C_INSET),
        ("BOX", (0, 0), (-1, -1), 0.7, C_BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.55, C_BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(prov_tbl)
    story.append(Spacer(1, 11))

    # 3. 4-Cell KPI Strip (Verdict derived strictly from Diagnostic Status)
    status_hex = status_info["color"].hexval()
    corr_color_hex = (
        C_INK_MUTED.hexval()
        if _status_key(overall_status) == "insufficient"
        else (
            C_SAGE.hexval() if corr >= 0.98 else
            C_OCHRE.hexval() if corr >= 0.90 else
            C_TERRA.hexval() if corr >= 0.80 else
            C_CRIMSON.hexval()
        )
    )
    dev_color_hex = C_INK_MUTED.hexval() if _status_key(overall_status) == "insufficient" else C_TERRA.hexval()
    peak_note = f"Peak at {_fmt_hz(peak_freq)} ({peak_band})" if peak_freq is not None else "No overlapping peak"

    kpi_cells = [
        [
            Paragraph("DIAGNOSTIC STATUS", S["kpi_label"]),
            _StatusHeadingFlowable(status_info, severity, fonts),
            Paragraph(
                f"ML Signature: <b>{_esc(fault_type)}</b> ({confidence:.1f}% conf.)",
                S["kpi_sub"],
            ),
        ],
        [
            Paragraph("COMPOSITE SCORE", S["kpi_label"]),
            Paragraph(
                f"{composite_score:.1f}<font size='8.2' color='{C_INK_MUTED.hexval()}'> / 100</font>",
                S["kpi_num"],
            ),
            Paragraph("60% worst-band CCF + 40% ML", S["kpi_note"]),
        ],
        [
            Paragraph("GLOBAL CORRELATION (r)", S["kpi_label"]),
            Paragraph(
                f"<font color='{corr_color_hex}'>{corr:.4f}</font>" if _status_key(overall_status) != "insufficient" else f"<font color='{corr_color_hex}'>—</font>",
                S["kpi_num"],
            ),
            Paragraph("Threshold: ≥ 0.98 Healthy", S["kpi_note"]),
        ],
        [
            Paragraph("MAX DEVIATION (ΔdB)", S["kpi_label"]),
            Paragraph(
                f"<font color='{dev_color_hex}'>{shift:.2f}</font><font size='8.2' color='{C_INK_MUTED.hexval()}'> dB</font>" if _status_key(overall_status) != "insufficient" else f"<font color='{dev_color_hex}'>—</font>",
                S["kpi_num"],
            ),
            Paragraph(_esc(peak_note), S["kpi_note"]),
        ],
    ]
    kpi_tbl = Table([kpi_cells], colWidths=[192, 114, 108, CONTENT_W - 414])
    kpi_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), status_info["tint"]),
        ("BACKGROUND", (1, 0), (-1, 0), C_WHITE),
        ("LINEBEFORE", (0, 0), (0, 0), 2.8, status_info["color"]),
        ("LINEABOVE", (0, 0), (-1, 0), 1.0, C_INK),
        ("LINEBELOW", (0, 0), (-1, 0), 0.7, C_BORDER),
        ("LINEAFTER", (0, 0), (2, 0), 0.6, C_BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(kpi_tbl)
    story.append(Spacer(1, 13))

    # 4. Section 01 — Stacked Bode Magnitude + |ΔdB| Residual Plot
    story.append(_SectionHead(
        "01",
        "Frequency Response Overlay & Magnitude Residual",
        "500-pt log grid · 20 Hz–1 MHz · no extrapolation",
        fonts,
    ))
    story.append(Spacer(1, 6))

    plot_inner_w = CONTENT_W - 14.0
    plot_max_h = 266.0 if explicit_bode is None else 210.0
    plot_flow = _scaled_image_flowable(bode_buf, plot_inner_w, plot_max_h) if bode_buf is not None else None
    if plot_flow is None:
        plot_flow = Paragraph(
            "<i>Frequency response plot data was not available for this diagnostic run.</i>",
            S["caption"],
        )

    phase_caption = "Phase recorded: Yes (see p. 2)" if has_phase else "Phase recorded: No"
    cap_tbl = Table(
        [[
            Paragraph(
                "Top: Magnitude comparison with IEEE sub-band partitions. Bottom: Unsigned |ΔdB| = |Test − Baseline| on shared log-f axis.",
                S["caption"],
            ),
            Paragraph(phase_caption, S["caption_r"]),
        ]],
        colWidths=[plot_inner_w - 122, 122],
    )
    cap_tbl.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ("LINEABOVE", (0, 0), (-1, -1), 0.5, C_CANVAS_SUB),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))

    plot_card = Table([[plot_flow], [cap_tbl]], colWidths=[CONTENT_W])
    plot_card.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.7, C_BORDER),
        ("BACKGROUND", (0, 0), (-1, -1), C_WHITE),
        ("ALIGN", (0, 0), (0, 0), "CENTER"),
        ("TOPPADDING", (0, 0), (0, 0), 6),
        ("BOTTOMPADDING", (0, 0), (0, 0), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 1), (0, 1), 0),
        ("BOTTOMPADDING", (0, 1), (0, 1), 4),
    ]))
    story.append(plot_card)
    story.append(Spacer(1, 13))

    # 5. Section 02 — Diagnostic Sub-bands Table (light header, crisp bottom rule)
    story.append(_SectionHead(
        "02",
        "Diagnostic Sub-bands (IEEE C57.149)",
        "Physics floor: worst valid sub-band governs status",
        fonts,
    ))
    story.append(Spacer(1, 5))

    sb_rows = [[
        Paragraph("SUB-BAND & PHYSICAL DOMAIN", S["th"]),
        Paragraph("FREQUENCY", S["th"]),
        Paragraph("CCF (ρ)", S["th_r"]),
        Paragraph("THRESHOLD SCALE", S["th"]),
        Paragraph("MAX ΔdB", S["th_r"]),
        Paragraph("STATUS", S["th_c"]),
    ]]
    for _code, band in bands:
        b_info = _status_info(band["status"])
        ccf_txt = "—" if band["ccf"] is None else f"{band['ccf']:.4f}"
        dev_txt = "—" if band["max_dev"] is None else f"{band['max_dev']:.2f} dB"
        ccf_hex = C_INK_MUTED.hexval() if band["ccf"] is None else b_info["color"].hexval()
        dev_hex = (
            C_INK_MUTED.hexval()
            if band["max_dev"] is None
            else (C_CRIMSON.hexval() if _status_key(band["status"]) == "critical" else C_INK.hexval())
        )
        sb_rows.append([
            [
                Paragraph(_esc(band["name"]), S["band_name"]),
                Paragraph(_esc(band["domain"]), S["band_comp"]),
            ],
            Paragraph(_esc(band["range"]), S["mono_cell"]),
            Paragraph(f"<font color='{ccf_hex}'><b>{ccf_txt}</b></font>", S["mono_cell_r"]),
            _CCFBarFlowable(band["ccf"], band["status"], fonts, bar_w=88.0),
            Paragraph(f"<font color='{dev_hex}'>{dev_txt}</font>", S["mono_cell_r"]),
            _StatusBadgeFlowable(band["status"], fonts, compact=False),
        ])

    sb_tbl = Table(sb_rows, colWidths=[160, 62, 54, 106, 62, CONTENT_W - 444])
    sb_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_CANVAS_SUB),
        ("LINEABOVE", (0, 0), (-1, 0), 0.7, C_BORDER),
        ("LINEBELOW", (0, 0), (-1, 0), 1.2, C_INK),
        ("LINEBELOW", (0, 1), (-1, -1), 0.6, C_BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [C_WHITE, C_INSET]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (5, 1), (5, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, 0), 6),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
        ("TOPPADDING", (0, 1), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(sb_tbl)
    story.append(Spacer(1, 13))

    # 6. Executive Finding Strip
    valid_bands = [(c, b) for c, b in bands if b["ccf"] is not None and _status_key(b["status"]) != "insufficient"]
    rank_map = {"critical": 3, "danger": 2, "warning": 1, "healthy": 0, "insufficient": -1}
    if valid_bands:
        _, worst_b = max(
            valid_bands,
            key=lambda item: (rank_map.get(_status_key(item[1]["status"]), -1), -float(item[1]["ccf"])),
        )
        if _status_key(overall_status) == "healthy" and float(worst_b["ccf"]) >= 0.999:
            worst_summary = " All evaluated diagnostic sub-bands match within healthy IEEE C57.149 limits."
        else:
            worst_summary = (
                f" Worst valid sub-band is <b>{_esc(worst_b['name'])}</b> "
                f"(ρ = {worst_b['ccf']:.4f}, ΔdB = {worst_b['max_dev']:.2f} dB)."
            )
    else:
        worst_summary = " No diagnostic sub-band met the 10-point IEEE C57.149 minimum."

    warn_note = (
        " Review data-quality warnings and detailed protocol on page 2."
        if warnings_list
        else " Detailed component-level guidance and standards thresholds appear on page 2."
    )
    exec_label = (
        "EXECUTIVE FINDING · ACTION REQUIRED"
        if _status_key(overall_status) in ("critical", "danger")
        else ("EXECUTIVE FINDING · REVIEW RECOMMENDED" if _status_key(overall_status) in ("warning", "insufficient") else "EXECUTIVE FINDING · NORMAL CONDITION")
    )
    exec_tbl = Table(
        [[[
            Paragraph(exec_label, S["exec_label"]),
            Paragraph(f"{_esc(primary_rec)}{worst_summary}{warn_note}", S["exec_body"]),
        ]]],
        colWidths=[CONTENT_W],
    )
    exec_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), C_CANVAS),
        ("LINEBEFORE", (0, 0), (0, 0), 2.5, C_TERRA if _status_key(overall_status) != "healthy" else C_SAGE),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 11),
        ("RIGHTPADDING", (0, 0), (-1, -1), 11),
    ]))
    story.append(exec_tbl)

    # ═══════════════════════════════════════════
    # PAGE 2 — Interpretation, Standards & Audit
    # ═══════════════════════════════════════════
    story.append(NextPageTemplate("page2"))
    story.append(PageBreak())

    # Section 03 — Data Quality & Soft Warnings
    warn_count_label = f"{len(warnings_list)} warning{'s' if len(warnings_list) != 1 else ''} recorded"
    story.append(_SectionHead("03", "Data Quality & Soft Warnings", warn_count_label, fonts))
    story.append(Spacer(1, 6))

    if warnings_list:
        warn_flows = [_WarningHeaderFlowable(fonts), Spacer(1, 4)]
        for w in warnings_list:
            if isinstance(w, dict):
                w_code = _clean_text(w.get("code")) or "warning"
                w_msg = _normalize_warning_text(w.get("message") or "")
            else:
                w_code = "warning"
                w_msg = _normalize_warning_text(w)
            warn_flows.append(Paragraph(
                f"<font name='{fonts['mono_semi']}' size='6.5' color='{C_OCHRE.hexval()}'>"
                f"[{_esc(w_code)}]</font>&nbsp;&nbsp;{_esc(w_msg)}",
                S["warn_item"],
            ))
            warn_flows.append(Spacer(1, 2))
        warn_tbl = Table([[warn_flows]], colWidths=[CONTENT_W])
        warn_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), C_OCHRE_TINT),
            ("BOX", (0, 0), (-1, -1), 0.7, C_OCHRE_BORDER),
            ("LINEBEFORE", (0, 0), (0, 0), 2.8, C_OCHRE),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ]))
        story.append(warn_tbl)
    else:
        clean_tbl = Table(
            [[Paragraph(
                f"<font name='{fonts['mono_semi']}' size='6.5' color='{C_SAGE.hexval()}'>[OK]</font>"
                "&nbsp;&nbsp;No soft warnings or data-quality caveats were recorded for this diagnostic run.",
                S["warn_item"],
            )]],
            colWidths=[CONTENT_W],
        )
        clean_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), C_SAGE_TINT),
            ("BOX", (0, 0), (-1, -1), 0.65, C_SAGE_BORDER),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ]))
        story.append(clean_tbl)

    # Section 04 — Conditional Phase Response Trace
    sec_num_rec = "04"
    sec_num_std = "05"
    if has_phase and phase_buf is not None:
        story.append(Spacer(1, 9))
        story.append(_SectionHead(
            "04",
            "Phase Response Trace",
            "Shown when phase angle is recorded in test sweep",
            fonts,
        ))
        story.append(Spacer(1, 4))
        ph_flow = _scaled_image_flowable(phase_buf, CONTENT_W - 14.0, 118.0)
        base_has_phase = False
        if base_native_phases:
            base_has_phase = sum(1 for v in base_native_phases if v is not None) >= 2
        ph_cap_text = (
            f"Native phase angle (°) of test sweep {asset_display} ({int(native_pt_count) if native_pt_count else len(native_freqs)} pts). "
            + (
                "Baseline phase angle overlaid for direct comparison."
                if base_has_phase
                else f"Reference sweep {baseline_filename or 'baseline'} does not contain phase data, so no baseline overlay is plotted."
            )
        )
        ph_card = Table(
            [[ph_flow], [Paragraph(_esc(ph_cap_text), S["caption"])]],
            colWidths=[CONTENT_W],
        )
        ph_card.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.7, C_BORDER),
            ("BACKGROUND", (0, 0), (-1, -1), C_WHITE),
            ("ALIGN", (0, 0), (0, 0), "CENTER"),
            ("TOPPADDING", (0, 0), (0, 0), 5),
            ("BOTTOMPADDING", (0, 0), (0, 0), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("LINEABOVE", (0, 1), (0, 1), 0.5, C_CANVAS_SUB),
            ("TOPPADDING", (0, 1), (0, 1), 4),
            ("BOTTOMPADDING", (0, 1), (0, 1), 4),
        ]))
        story.append(ph_card)
        sec_num_rec = "05"
        sec_num_std = "06"

    # Section 04/05 — Recommended Action & Component-Level Guidance
    story.append(Spacer(1, 9))
    story.append(_SectionHead(
        sec_num_rec,
        "Recommended Action & Component-Level Guidance",
        f"Keyed to Diagnostic Status: {status_info['label']}",
        fonts,
    ))
    story.append(Spacer(1, 4))

    rec_card = Table(
        [[[
            Paragraph(_esc(primary_rec), S["rec_lead"]),
            Paragraph(
                f"<font color='{status_info['color'].hexval()}'><b>{_esc(status_info['protocol_title'])}:</b></font> "
                f"{_esc(status_info['protocol_body'])}",
                S["rec_proto"],
            ),
        ]]],
        colWidths=[CONTENT_W],
    )
    rec_card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), C_INSET),
        ("BOX", (0, 0), (-1, -1), 0.7, C_BORDER),
        ("LINEBEFORE", (0, 0), (0, 0), 2.8, status_info["color"]),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(rec_card)
    story.append(Spacer(1, 6))

    guide_short_dom = {
        "LF": "< 2 kHz · Core",
        "MF": "2–100 kHz · Winding",
        "HF": "> 100 kHz · Leads / Setup",
    }
    guide_rows = [[
        Paragraph("DIAGNOSTIC SUB-BAND", S["th"]),
        Paragraph("STATUS", S["th"]),
        Paragraph("PHYSICAL INTERPRETATION & RECOMMENDED FOLLOW-UP", S["th"]),
    ]]
    for code, band in bands:
        guide_rows.append([
            [
                Paragraph(_esc(band["name"]), S["band_name"]),
                Paragraph(
                    f"<font name='{fonts['mono']}' size='6.1' color='{C_INK_MUTED.hexval()}'>"
                    f"{_esc(guide_short_dom[code])}</font>",
                    S["band_comp"],
                ),
            ],
            _StatusBadgeFlowable(band["status"], fonts, compact=True),
            Paragraph(_esc(_band_guidance_text(code, band, fault_type)), S["guide_body"]),
        ])
    guide_tbl = Table(guide_rows, colWidths=[126, 86, CONTENT_W - 212])
    guide_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_CANVAS_SUB),
        ("LINEABOVE", (0, 0), (-1, 0), 0.7, C_BORDER),
        ("LINEBELOW", (0, 0), (-1, 0), 1.1, C_INK),
        ("LINEBELOW", (0, 1), (-1, -1), 0.6, C_BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [C_WHITE, C_INSET]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, 0), 4.5),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 4.5),
        ("TOPPADDING", (0, 1), (-1, -1), 5.5),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 5.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(guide_tbl)

    # Section 05/06 — Standards Thresholds & Methodology
    std_head = _SectionHead(
        sec_num_std,
        "Standards Thresholds & Methodology",
        "IEEE C57.149-2012 · IEC 60076-18",
        fonts,
    )

    thresh_rows = [[
        Paragraph("STATUS", S["th"]),
        Paragraph("CCF (ρ) BAND", S["th"]),
        Paragraph("SEVERITY", S["th"]),
        Paragraph("INTERPRETATION", S["th"]),
    ]]
    for st_name, ccf_band, sev_lbl, interp in [
        ("Healthy", "≥ 0.98", "Low", "Normal signature match"),
        ("Warning", "0.90–0.98", "Medium", "Minor / monitor & DGA"),
        ("Danger", "0.80–0.90", "High", "Substantial deviation"),
        ("Critical", "< 0.80", "High", "Severe fault condition"),
        ("Insufficient Data", "< 10 pts", "Unknown", "Below min. resolution"),
    ]:
        thresh_rows.append([
            _StatusBadgeFlowable(st_name, fonts, compact=True),
            Paragraph(f"<font name='{fonts['mono']}' size='6.5' color='{C_INK.hexval()}'>{ccf_band}</font>", S["thresh_body"]),
            Paragraph(sev_lbl, S["thresh_body"]),
            Paragraph(interp, S["thresh_body"]),
        ])

    thresh_w = 266.0
    thresh_tbl = Table(thresh_rows, colWidths=[74, 54, 46, thresh_w - 174])
    thresh_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_CANVAS_SUB),
        ("BOX", (0, 0), (-1, -1), 0.7, C_BORDER),
        ("LINEBELOW", (0, 0), (-1, 0), 1.0, C_INK),
        ("LINEBELOW", (0, 1), (-1, -2), 0.5, C_BORDER_SOFT),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, 0), 4.0),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 4.0),
        ("TOPPADDING", (0, 1), (-1, -1), 3.8),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 3.8),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))

    method_w = CONTENT_W - thresh_w - 12.0
    method_box = Table(
        [[[
            Paragraph("HYBRID SCORING & GUARDRAILS", S["method_head"]),
            Paragraph(
                "<b>Deterministic Physics Floor:</b> Overall Diagnostic Status is governed "
                "strictly by the worst-performing valid sub-band. The ML classifier may escalate "
                "severity for a detected fault signature, but can never downgrade a physics violation.",
                S["method_body"],
            ),
            Paragraph(
                "<b>Composite Score (0–100):</b> Computed as 60% worst valid sub-band CCF "
                "(×100, clamped) + 40% ML fault confidence.",
                S["method_body"],
            ),
            Spacer(1, 2),
            _RuleFlowable(width=method_w - 18, color=C_BORDER_SOFT, thickness=0.55),
            Spacer(1, 3),
            Paragraph(
                "<b>Exact-Identity Guard:</b> Sweeps identical within 10<super>-9</super> dB "
                "bypass ML noise escalation and classify as Healthy (100.0%). Curves are "
                "aligned on a 500-point log grid without extrapolation.",
                S["method_foot"],
            ),
        ]]],
        colWidths=[method_w],
    )
    method_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), C_INSET),
        ("BOX", (0, 0), (-1, -1), 0.7, C_BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 6.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 8.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8.5),
    ]))

    std_tbl = Table([[thresh_tbl, "", method_box]], colWidths=[thresh_w, 12.0, method_w])
    std_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(Spacer(1, 10))
    story.append(KeepTogether([std_head, Spacer(1, 4.5), std_tbl]))

    # Note: Phase absence summary when phase plot was omitted
    if not has_phase:
        story.append(Spacer(1, 10))
        note_tbl = Table(
            [[Paragraph(
                f"<font name='{fonts['mono_semi']}' size='6.1' color='{C_INK_MUTED.hexval()}'>PHASE DATA</font>"
                "&nbsp;&nbsp;Phase angle measurements were not recorded in this test sweep; the conditional Phase Response panel is omitted.",
                S["caption"],
            )]],
            colWidths=[CONTENT_W],
        )
        note_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), C_INSET),
            ("BOX", (0, 0), (-1, -1), 0.6, C_BORDER),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ]))
        story.append(note_tbl)

    doc.build(story)

    if output_buffer is not None:
        output_buffer.seek(0)
        return output_buffer

    return output_path
