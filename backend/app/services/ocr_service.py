"""No-Tesseract Hybrid Prescription OCR and conservative extraction service.

Pipeline:
1. Digital PDF pages (>= 20 non-whitespace chars) -> PyMuPDF native `pdf_text`.
2. Scanned PDF pages & JPG/PNG images -> Pillow/NumPy preprocessing + horizontal
   line segmentation -> lazy-loaded CPU Hugging Face TrOCR models:
   - Printed lines: `microsoft/trocr-small-printed`
   - Handwritten lines: `microsoft/trocr-small-handwritten`
3. Structuring -> Conservative regex parser (`parse_prescription_text`) by default.
   Optional Groq JSON structuring only runs when explicitly enabled via
   `OCR_GROQ_STRUCTURING_ENABLED=true` and after strict PII redaction.

Medical safety rules:
- Never fabricate text when OCR fails or models are unavailable.
- Never claim TrOCR sequence scores are calibrated confidence probabilities.
- Never guess unclear medicine names or infer missing dosages/frequencies.
- All extracted OCR fields default to `needs_review` and `requires_manual_review=True`.
"""

import io
import json
import logging
import re
from collections.abc import Callable
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np
import pymupdf
from PIL import Image, ImageFilter, ImageOps

from app.config import settings
from app.schemas.prescription import (
    ExtractedField,
    ExtractedMedicineItem,
    FieldReviewStatus,
    OCRPageResult,
    PrescriptionExtraction,
)

logger = logging.getLogger(__name__)

# Conservative regexes that match clearly written prescription patterns.
_MONTH_MAP: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_DATE_NUMERIC_RE = re.compile(
    r"(?:date\s*[:\-]?\s*)?(\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}\b)",
    re.IGNORECASE,
)
_DATE_TEXT_RE = re.compile(
    r"\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|"
    r"january|february|march|april|june|july|august|september|october|november|december)"
    r"\.?\s+(\d{2,4})\b",
    re.IGNORECASE,
)
_DATE_MDY_TEXT_RE = re.compile(
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|"
    r"january|february|march|april|june|july|august|september|october|november|december)"
    r"\.?\s+(\d{1,2}),?\s+(\d{2,4})\b",
    re.IGNORECASE,
)
_DOCTOR_RE = re.compile(
    r"\b(Dr\.?\s+[A-Z][A-Za-z.\s]{1,50}?)(?=\s*(?:\n|$|,|;|\||Reg|MBBS|MD|Date))",
)
_RX_LINE_RE = re.compile(
    r"^\s*(?:[^A-Za-z0-9\n]{0,3}\s*(?:[Il|]\s+)?)?(?:[A-Za-z0-9]{1,2}[.)]\s+|[-*:]\s+)?(?:Rx[:.\s]+|(?:Medicine|Medication|Drug|Adv(?:ice)?)\s*[:.]\s*|(?:Tab(?:let)?s?|Cap(?:sule)?s?|Syp|Syr(?:up)?|Inj(?:ection)?|Oint(?:ment)?|Gel|Drops?)\.?\s+|(?:T|C)\s*[:.\-]\s*)?([A-Za-z][A-Za-z0-9\s\-]{1,45}?)[.,:;!'\"]*\s+(\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|mL|IU|units?))(.*)$",
    re.IGNORECASE,
)
_MED_FORM_PREFIX_RE = re.compile(
    r"^\s*(?:[^A-Za-z0-9\n]{0,3}\s*(?:[Il|]\s+)?)?(?:[A-Za-z0-9]{1,2}\s*[).]\s+|[-*:]\s+)*(?:Rx\s*[:.,]?\s+|(?:Medicine|Medication|Drug|Adv(?:ice)?)\s*[:.]\s*|(?:Tab(?:let)?s?|Cap(?:sule)?s?|Syp|Syr(?:up)?|Inj(?:ection)?|Oint(?:ment)?|Cream|Gel|Drops?)\s*[:.\-]\s*|(?:Tab(?:let)?s?|Cap(?:sule)?s?|Syp|Syr(?:up)?|Inj(?:ection)?)\s+|(?:T|C)\s*[:.\-]\s*)(.+)$",
    re.IGNORECASE,
)
_STRENGTH_RE = re.compile(r"\b(\d+(?:\.\d+)?\s*(?:mg|mcg|g|IU|units?))\b", re.IGNORECASE)
_STANDALONE_STRENGTH_RE = re.compile(r"^\s*(\d+(?:\.\d+)?\s*(?:mg|mcg|g|IU|units?))\s*$", re.IGNORECASE)
_DOSE_ADMIN_RE = re.compile(
    r"\b(\d+(?:\s*/\s*\d+|\.\d+)?\s*(?:tablet(?:s)?|tab(?:s)?|capsule(?:s)?|cap(?:s)?|teaspoon(?:s)?|tsp|tablespoon(?:s)?|tbsp|ml|mL|drops?|puffs?|sachets?))\b",
    re.IGNORECASE,
)
_FORM_HINT_RE = re.compile(
    r"(?:^\s*(?:[^A-Za-z0-9\n]{0,3}\s*(?:[Il|]\s+)?)?(?:[A-Za-z0-9]{1,2}\s*[).]\s+|[-*:]\s+)*)"
    r"(Tab(?:let)?s?|Cap(?:sule)?s?|Syp|Syr(?:up)?|Inj(?:ection)?|Oint(?:ment)?|Cream|Gel|Drops?|Inhaler|T(?=\s*[:.\-])|C(?=\s*[:.\-]))\b",
    re.IGNORECASE,
)
_FORM_NORMALIZATION: dict[str, str] = {
    "t": "Tablet",
    "tab": "Tablet",
    "tablet": "Tablet",
    "tablets": "Tablet",
    "c": "Capsule",
    "cap": "Capsule",
    "capsule": "Capsule",
    "capsules": "Capsule",
    "syp": "Syrup",
    "syr": "Syrup",
    "syrup": "Syrup",
    "inj": "Injection",
    "injection": "Injection",
    "oint": "Ointment",
    "ointment": "Ointment",
    "cream": "Cream",
    "gel": "Gel",
    "drops": "Drops",
    "drop": "Drops",
    "inhaler": "Inhaler",
}
_REGIMEN_RE = re.compile(
    r"(?<![/\d])((?:1/2|[01OoIl|])\s*[-\u2013\u2014]\s*(?:1/2|[01OoIl|])\s*[-\u2013\u2014]\s*(?:1/2|[01OoIl|]))(?![/\d])"
)
_FOOD_RE = re.compile(
    r"\b("
    r"(?:30|15|20|45|60)\s*(?:minutes?|mins?)\s+(?:before|after)\s+(?:food|meals?)|"
    r"(?:1/2|half\s+(?:an\s+)?)\s*(?:hour|hr)\s+(?:before|after)\s+(?:food|meals?)|"
    r"on\s+(?:an\s+)?empty\s+stomach|empty\s+stomach|"
    r"before\s+meals?|after\s+meals?|with\s+meals?|"
    r"after\s+food|before\s+food|with\s+food"
    r")\b",
    re.IGNORECASE,
)
_FREQ_RE = re.compile(
    r"\b(once\s+(?:daily|a\s+day)|twice\s+(?:daily|a\s+day)|thrice\s+(?:daily|a\s+day)|"
    r"three\s+times\s+(?:daily|a\s+day)|four\s+times\s+(?:daily|a\s+day)|"
    r"every\s+\d+(?:\s*[-–]\s*\d+)?\s*(?:hours?|hrs?)|at\s+bedtime|as\s+needed|"
    r"OD|BD|BID|TDS|TID|QID|QD|PRN|HS)\b",
    re.IGNORECASE,
)
_DURATION_RE = re.compile(
    r"\b((?:(?:for|x)\s*)?\d+\s*(?:day|days|wk|wks|week|weeks|mo|month|months))\b",
    re.IGNORECASE,
)
_PRICE_OR_NOISE_LINE_RE = re.compile(
    r"^\s*(?:rs\.?|inr|\$|total|amount|bill|mrp|reg\.?\s*no|page\s+\d+|op\s+no|1\s+0{3,}.*)\b",
    re.IGNORECASE,
)
_ROUTE_RE = re.compile(
    r"\b(oral(?:ly)?|PO|IV|intravenous|IM|intramuscular|topical(?:ly)?|"
    r"subcutaneous|SC|inhal(?:ed|ation)|ophthalmic|otic|nasal|sublingual)\b",
    re.IGNORECASE,
)
_GENERIC_RE = re.compile(r"\(([^)]{2,60})\)")
_INSCRIPTION_START_RE = re.compile(r"^\s*\(?\s*inscription\s*\)?\s*$", re.IGNORECASE)
_INSCRIPTION_END_RE = re.compile(
    r"^\s*\(?\s*(?:subscription|signa|signe|sigma|sigme|sig|mfgr|lot\s*no|exp\s*date|filled\s*by|signature)",
    re.IGNORECASE,
)
_SIGNA_START_RE = re.compile(r"^\s*\(?\s*(?:signa|signe|sigma|sigme|sig)\s*[:.)]?\s*$", re.IGNORECASE)
_SIGNA_INLINE_RE = re.compile(r"^\s*(?:sig(?:na)?|segi?|directions?)(?:\s*[:.\-]\s*|\s+(?=\d))(.+)$", re.IGNORECASE)
_SIGNATURE_LABEL_RE = re.compile(r"\bsignature\b", re.IGNORECASE)

# PII redaction regexes applied strictly before any optional Groq text structuring
_PII_LABELED_LINE_RE = re.compile(
    r"^(\s*(?:patient(?:\s+name)?|name|pt\.?\s*name|guardian|father|mother|husband|wife|"
    r"age\s*/?\s*sex|dob|date\s+of\s+birth|gender|sex|phone|tel(?:ephone)?|mobile|mob|"
    r"contact|e-?mail|address|residence|mrn|uhid|opd|ipd|patient\s*id|reg(?:istration)?\s*(?:no|id|#))\s*[:\-]\s*)(.+)$",
    re.IGNORECASE | re.MULTILINE,
)
_PII_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PII_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d\s\-()]{7,16}\d)(?!\d)")

_MIN_NATIVE_PDF_CHARS = 20
_model_lock = Lock()


def _normalize_date_to_iso(raw_text: str) -> str | None:
    """Parse common written/numeric dates into YYYY-MM-DD when unambiguous."""
    text = raw_text.strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", text):
        try:
            return date.fromisoformat(text).isoformat()
        except ValueError:
            return None

    m_text = _DATE_TEXT_RE.search(text)
    if m_text:
        day_val = int(m_text.group(1))
        month_val = _MONTH_MAP.get(m_text.group(2).lower())
        year_val = int(m_text.group(3))
        if year_val < 100:
            year_val += 2000 if year_val <= 30 else 1900
        if month_val:
            try:
                return date(year_val, month_val, day_val).isoformat()
            except ValueError:
                return None

    m_mdy = _DATE_MDY_TEXT_RE.search(text)
    if m_mdy:
        month_val = _MONTH_MAP.get(m_mdy.group(1).lower())
        day_val = int(m_mdy.group(2))
        year_val = int(m_mdy.group(3))
        if year_val < 100:
            year_val += 2000 if year_val <= 30 else 1900
        if month_val:
            try:
                return date(year_val, month_val, day_val).isoformat()
            except ValueError:
                return None

    parts = re.split(r"[/\-]", text)
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        a, b, c = int(parts[0]), int(parts[1]), int(parts[2])
        if c < 100:
            c += 2000 if c <= 30 else 1900
        day_val, month_val = (b, a) if b > 12 and a <= 12 else (a, b)
        try:
            return date(c, month_val, day_val).isoformat()
        except ValueError:
            return None
    return None


def _normalize_document_background(rgb: Image.Image) -> Image.Image:
    """Flatten uneven camera lighting, shadows, and soft watermarks into uniform light paper."""
    gray_img = ImageOps.grayscale(rgb)
    w, h = gray_img.size
    if w < 32 or h < 32:
        return rgb

    sw, sh = max(16, w // 4), max(16, h // 4)
    small = gray_img.resize((sw, sh), Image.Resampling.BILINEAR)
    bg_small = small.filter(ImageFilter.MaxFilter(size=15)).filter(ImageFilter.GaussianBlur(radius=6))
    bg_full = bg_small.resize((w, h), Image.Resampling.BILINEAR)

    g_arr = np.asarray(gray_img, dtype=np.float32)
    b_arr = np.maximum(np.asarray(bg_full, dtype=np.float32), 40.0)
    norm = np.clip((g_arr / b_arr) * 255.0, 0.0, 255.0).astype(np.uint8)
    return Image.fromarray(norm, mode="L").convert("RGB")


def _suppress_non_text_structures(mask: np.ndarray) -> np.ndarray:
    """Remove thin form ruling lines, vertical dividers, and curly braces from segmentation mask.

    Never mutates the visual image fed to TrOCR; only prevents multi-line collapse.
    """
    h, w = mask.shape
    filtered = mask.copy()

    # 1. Remove thin continuous horizontal rules (1-6px thick, keeping thick text/test blocks)
    row_run_min = max(110, int(w * 0.24))
    for y in range(h):
        row = filtered[y]
        if int(row.sum()) < row_run_min:
            continue
        padded = np.concatenate(([False], row, [False]))
        diffs = np.diff(padded.astype(np.int8))
        starts = np.where(diffs == 1)[0]
        ends = np.where(diffs == -1)[0]
        y_lo, y_hi = max(0, y - 6), min(h, y + 7)
        for s, e in zip(starts, ends):
            if (e - s) >= row_run_min:
                sample_cols = np.linspace(s, max(s, e - 1), num=min(12, e - s), dtype=int)
                thickness = float(np.median(mask[y_lo:y_hi, sample_cols].sum(axis=0)))
                if thickness <= 6.5:
                    filtered[y, s:e] = False

    # 2. Suppress tall narrow vertical rules / left-margin curly braces '{' and page-border blobs
    min_tall_h = max(68, int(h * 0.08))
    max_brace_w = max(62, int(w * 0.095))
    try:
        from scipy import ndimage

        labeled, num_features = ndimage.label(
            filtered,
            structure=np.ones((3, 3), dtype=np.int8),
        )
        if num_features > 0:
            slices = ndimage.find_objects(labeled)
            for comp_idx, slc in enumerate(slices, start=1):
                if slc is None:
                    continue
                ys_slc, xs_slc = slc
                ch = ys_slc.stop - ys_slc.start
                cw = xs_slc.stop - xs_slc.start
                is_brace_or_rule = ch >= min_tall_h and cw <= max_brace_w
                is_giant_border = (ch >= int(h * 0.25) and cw >= int(w * 0.42)) or (ch >= int(h * 0.30))
                if is_brace_or_rule or is_giant_border:
                    region = labeled[slc] == comp_idx
                    filtered[slc][region] = False
        return filtered
    except ImportError:
        pass

    visited = np.zeros_like(filtered, dtype=bool)
    ys, xs = np.where(filtered)
    for sy, sx in zip(ys, xs):
        if visited[sy, sx]:
            continue
        stack = [(int(sy), int(sx))]
        visited[sy, sx] = True
        coords: list[tuple[int, int]] = []
        min_y = max_y = int(sy)
        min_x = max_x = int(sx)
        while stack:
            cy, cx = stack.pop()
            coords.append((cy, cx))
            if cy < min_y:
                min_y = cy
            if cy > max_y:
                max_y = cy
            if cx < min_x:
                min_x = cx
            if cx > max_x:
                max_x = cx
            for ny in range(max(0, cy - 1), min(h - 1, cy + 1) + 1):
                for nx in range(max(0, cx - 1), min(w - 1, cx + 1) + 1):
                    if filtered[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        stack.append((ny, nx))

        ch = max_y - min_y + 1
        cw = max_x - min_x + 1
        is_brace_or_rule = ch >= min_tall_h and cw <= max_brace_w
        is_giant_border = (ch >= int(h * 0.25) and cw >= int(w * 0.42)) or (ch >= int(h * 0.30))
        if is_brace_or_rule or is_giant_border:
            for cy, cx in coords:
                filtered[cy, cx] = False

    return filtered


def _mask_dark_exterior_margins(rgb: Image.Image) -> Image.Image:
    """Replace dark non-paper desk/table edges or book covers touching image borders with white."""
    gray = np.asarray(ImageOps.grayscale(rgb), dtype=np.uint8)
    h, w = gray.shape
    if h < 64 or w < 64:
        return rgb

    paper_bright = float(np.percentile(gray, 78))
    if paper_bright < 165.0:
        return rgb

    # Coarse 8x8 downsampled brightness check prevents erasing handwriting strokes inside white paper
    sh, sw = max(8, h // 8), max(8, w // 8)
    small = np.asarray(
        ImageOps.grayscale(rgb).resize((sw, sh), Image.Resampling.BILINEAR),
        dtype=np.uint8,
    )
    dark_small = small < min(145.0, paper_bright - 55.0)
    if not np.any(dark_small):
        return rgb

    try:
        from scipy import ndimage

        # Erode/open away thin table border lines so they never bridge exterior shadows into the page interior
        solid_dark = ndimage.binary_opening(dark_small, structure=np.ones((3, 3), dtype=bool))
        if not np.any(solid_dark):
            return rgb

        labeled, num_features = ndimage.label(solid_dark)
        if num_features == 0:
            return rgb
        border_labels = (
            set(labeled[0, :].tolist())
            | set(labeled[-1, :].tolist())
            | set(labeled[:, 0].tolist())
            | set(labeled[:, -1].tolist())
        )
        border_labels.discard(0)
        if not border_labels:
            return rgb

        mask_small = np.isin(labeled, list(border_labels))
        # Only mask if exterior non-paper area doesn't cover the center excessively
        if float(mask_small.mean()) > 0.48:
            return rgb

        mask_img = Image.fromarray((mask_small.astype(np.uint8) * 255), mode="L").resize(
            (w, h),
            Image.Resampling.NEAREST,
        )
        mask_arr = np.asarray(mask_img) > 127
        out = np.asarray(rgb).copy()
        out[mask_arr] = 255
        return Image.fromarray(out, mode="RGB")
    except ImportError:
        return rgb


def _correct_small_skew(rgb: Image.Image) -> Image.Image:
    """Correct mild photo tilt (-4..+4 deg) when projection variance clearly improves."""
    gray = ImageOps.grayscale(rgb)
    scale_w = 320
    scale_h = max(60, int(gray.height * (scale_w / max(gray.width, 1))))
    small = gray.resize((scale_w, scale_h), Image.Resampling.BILINEAR)
    arr0 = np.asarray(small, dtype=np.float32)
    fg0 = arr0 < float(np.percentile(arr0, 80)) - 22.0
    if int(fg0.sum()) < 40:
        return rgb

    base_score = float(np.var(fg0.sum(axis=1)))
    best_angle = 0.0
    best_score = base_score
    for angle in (-3.5, -2.0, 2.0, 3.5):
        rot = small.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=255)
        rarr = np.asarray(rot, dtype=np.float32)
        rfg = rarr < float(np.percentile(rarr, 80)) - 22.0
        score = float(np.var(rfg.sum(axis=1)))
        if score > best_score:
            best_score = score
            best_angle = angle

    if best_angle != 0.0 and base_score > 0.0 and best_score >= base_score * 1.12:
        return rgb.rotate(best_angle, resample=Image.Resampling.BICUBIC, fillcolor=(255, 255, 255))
    return rgb


def preprocess_image(image: Image.Image) -> Image.Image:
    """Normalize orientation, clamp dimensions, clean desk borders, deskew, and flatten lighting."""
    oriented = ImageOps.exif_transpose(image)
    rgb = oriented.convert("RGB")

    max_dim = max(400, int(settings.OCR_MAX_IMAGE_DIMENSION))
    if max(rgb.width, rgb.height) > max_dim:
        rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    elif rgb.width < 960:
        scale = min(2.0, 960 / max(rgb.width, 1))
        new_size = (int(rgb.width * scale), int(rgb.height * scale))
        rgb = rgb.resize(new_size, Image.Resampling.LANCZOS)

    rgb = _mask_dark_exterior_margins(rgb)
    rgb = _normalize_document_background(rgb)
    rgb = _correct_small_skew(rgb)
    return rgb


def segment_text_lines(
    image: Image.Image,
    max_lines: int | None = None,
) -> tuple[list[Image.Image], bool]:
    """Segment a preprocessed RGB image into cropped single-line RGB images.

    Combines adaptive ink thresholding, structural divider/curly-brace suppression,
    wide-column X-Y splitting, and deep recursive horizontal valley splitting.
    Returns (line_crops, was_truncated).
    """
    limit = max_lines or max(1, int(settings.OCR_MAX_LINES_PER_PAGE))
    gray = np.asarray(ImageOps.grayscale(image), dtype=np.uint8)
    height, width = gray.shape
    if height == 0 or width == 0:
        return [], False

    bg_level = float(np.percentile(gray, 90))
    min_level = float(np.min(gray))
    contrast_span = bg_level - min_level
    if contrast_span < 18.0:
        return [], False

    ink_threshold = min(bg_level - max(18.0, contrast_span * 0.28), 205.0)
    raw_ink = gray < ink_threshold
    if height > 16 and width > 16:
        raw_ink[:3, :] = False
        raw_ink[-3:, :] = False
        raw_ink[:, :3] = False
        raw_ink[:, -3:] = False

    if int(raw_ink.sum()) < max(20, int(width * 0.04)):
        return [], False

    seg_mask = _suppress_non_text_structures(raw_ink)
    if int(seg_mask.sum()) < max(20, int(width * 0.03)):
        seg_mask = raw_ink

    max_single_h = max(56, min(78, int(width * 0.075)))

    def _segment_region(y0: int, y1: int, x0: int, x1: int, depth: int = 0) -> list[tuple[int, int, int, int]]:
        sub = seg_mask[y0:y1, x0:x1]
        sh, sw = sub.shape
        if sh < 10 or sw < 14 or int(sub.sum()) < 20:
            return []

        row_counts = sub.sum(axis=1)
        min_r = max(2, int(sw * 0.004))
        active = row_counts >= min_r
        spans: list[tuple[int, int]] = []
        in_span = False
        span_start = 0
        gap_count = 0
        for r in range(sh):
            if active[r]:
                if not in_span:
                    in_span = True
                    span_start = r
                gap_count = 0
            elif in_span:
                gap_count += 1
                if gap_count > 3:
                    spans.append((y0 + span_start, y0 + r - gap_count + 1))
                    in_span = False
                    gap_count = 0
        if in_span:
            spans.append((y0 + span_start, y0 + sh))

        out: list[tuple[int, int, int, int]] = []
        for ry0, ry1 in spans:
            if (ry1 - ry0) < 10:
                continue
            rsub = seg_mask[ry0:ry1, x0:x1]
            band_ink = int(rsub.sum())
            if band_ink < 18:
                continue
            xs = np.where(rsub.sum(axis=0) >= 1)[0]
            if xs.size == 0:
                continue
            cx0 = x0 + int(xs[0])
            cx1 = x0 + int(xs[-1]) + 1

            # Split across wide column dividers/margins so side annotations or left signatures isolate cleanly
            csub = seg_mask[ry0:ry1, cx0:cx1]
            c_active = csub.sum(axis=0) >= 1
            col_spans: list[tuple[int, int]] = []
            in_c, cs0, cg = False, 0, 0
            min_col_gap = (
                max(34, int(width * 0.036))
                if (ry1 - ry0) > max_single_h
                else max(48, int(width * 0.052))
            )
            for c in range(csub.shape[1]):
                if c_active[c]:
                    if not in_c:
                        in_c, cs0 = True, c
                    cg = 0
                elif in_c:
                    cg += 1
                    if cg > min_col_gap:
                        col_spans.append((cx0 + cs0, cx0 + c - cg + 1))
                        in_c, cg = False, 0
            if in_c:
                col_spans.append((cx0 + cs0, cx0 + csub.shape[1]))

            if len(col_spans) > 1 and depth < 6:
                for sx0, sx1 in col_spans:
                    out.extend(_segment_region(ry0, ry1, sx0, sx1, depth + 1))
                continue

            band_h = ry1 - ry0
            if band_h > max_single_h and depth < 6:
                band_rows = seg_mask[ry0:ry1, cx0:cx1].sum(axis=1)
                lo = max(14, int(band_h * 0.14))
                hi = min(band_h - 14, int(band_h * 0.86))
                if hi > lo:
                    valley_idx = lo + int(np.argmin(band_rows[lo:hi]))
                    top_rows = band_rows[:valley_idx]
                    bot_rows = band_rows[valley_idx + 1:]
                    top_ink = int(top_rows.sum())
                    bot_ink = int(bot_rows.sum())
                    min_half_ink = max(35, int(band_ink * 0.08))
                    top_peak = float(top_rows.max()) if top_rows.size else 0.0
                    bot_peak = float(bot_rows.max()) if bot_rows.size else 0.0
                    prominent_valley = (
                        band_rows[valley_idx] <= max(10, float(band_rows.mean()) * 0.65)
                        or band_rows[valley_idx] <= 0.45 * min(top_peak, bot_peak)
                    )
                    if (
                        prominent_valley
                        and valley_idx >= 14
                        and (band_h - valley_idx - 1) >= 14
                        and top_ink >= min_half_ink
                        and bot_ink >= min_half_ink
                    ):
                        out.extend(_segment_region(ry0, ry0 + valley_idx, cx0, cx1, depth + 1))
                        out.extend(_segment_region(ry0 + valley_idx + 1, ry1, cx0, cx1, depth + 1))
                        continue

            out.append((ry0, ry1, cx0, cx1))
        return out

    def _split_bimodal_vertical_components(
        ry0: int,
        ry1: int,
        cx0: int,
        cx1: int,
    ) -> list[Image.Image] | None:
        """Separate diagonally shifted or slightly overlapping 2-line stacks inside tall regions."""
        try:
            from scipy import ndimage
        except ImportError:
            return None

        sub_mask = seg_mask[ry0:ry1, cx0:cx1]
        sh, sw = sub_mask.shape
        if sh < max(78, int(max_single_h * 1.15)) or sh > 240:
            return None

        labeled, num = ndimage.label(sub_mask, structure=np.ones((3, 3), dtype=np.int8))
        if num < 3:
            return None

        slices = ndimage.find_objects(labeled)
        comps: list[tuple[int, int, int, int, int, float, int]] = []
        for idx, sl in enumerate(slices, start=1):
            if sl is None:
                continue
            ys, xs = sl
            area = int((labeled[sl] == idx).sum())
            if area < 8:
                continue
            comps.append((idx, ys.start, ys.stop, xs.start, xs.stop, 0.5 * (ys.start + ys.stop), area))

        tall_comps = [c for c in comps if (c[2] - c[1]) >= 10]
        if len(tall_comps) < 3:
            return None

        sorted_by_cy = sorted(tall_comps, key=lambda c: c[5])
        best_gap = -1.0
        split_cy = 0.0
        for idx in range(len(sorted_by_cy) - 1):
            gap = sorted_by_cy[idx + 1][5] - sorted_by_cy[idx][5]
            if gap > best_gap:
                best_gap = gap
                split_cy = 0.5 * (sorted_by_cy[idx][5] + sorted_by_cy[idx + 1][5])

        if best_gap < max(20.0, sh * 0.2):
            return None

        top_grp = [c for c in comps if c[5] <= split_cy]
        bot_grp = [c for c in comps if c[5] > split_cy]
        if not top_grp or not bot_grp:
            return None

        top_area = sum(c[6] for c in top_grp)
        bot_area = sum(c[6] for c in bot_grp)
        if min(top_area, bot_area) < 40:
            return None

        top_x0, top_x1 = min(c[3] for c in top_grp), max(c[4] for c in top_grp)
        bot_x0, bot_x1 = min(c[3] for c in bot_grp), max(c[4] for c in bot_grp)
        top_y0, top_y1 = min(c[1] for c in top_grp), max(c[2] for c in top_grp)
        bot_y0, bot_y1 = min(c[1] for c in bot_grp), max(c[2] for c in bot_grp)
        horiz_overlap = min(top_x1, bot_x1) - max(top_x0, bot_x0)
        if (top_y1 - top_y0) < 12 or (bot_y1 - bot_y0) < 12 or (top_x1 - top_x0) < 28 or (bot_x1 - bot_x0) < 28:
            return None
        if horiz_overlap < 10 and (bot_y0 - top_y1) < 4:
            return None

        split_crops: list[Image.Image] = []
        for grp, other in ((top_grp, bot_grp), (bot_grp, top_grp)):
            gy0 = max(0, min(c[1] for c in grp) - 8)
            gy1 = min(sh, max(c[2] for c in grp) + 8)
            gx0 = max(0, min(c[3] for c in grp) - 14)
            gx1 = min(sw, max(c[4] for c in grp) + 14)
            crop = image.crop((cx0 + gx0, ry0 + gy0, cx0 + gx1, ry0 + gy1)).copy()
            arr = np.asarray(crop).copy()
            other_mask = np.zeros((arr.shape[0], arr.shape[1]), dtype=bool)
            for oc in other:
                oy0 = max(0, oc[1] - gy0)
                oy1 = min(arr.shape[0], oc[2] - gy0)
                ox0 = max(0, oc[3] - gx0)
                ox1 = min(arr.shape[1], oc[4] - gx0)
                if oy1 > oy0 and ox1 > ox0:
                    other_mask[oy0:oy1, ox0:ox1] |= (
                        labeled[gy0 + oy0 : gy0 + oy1, gx0 + ox0 : gx0 + ox1] == oc[0]
                    )
            if np.any(other_mask):
                arr[ndimage.binary_dilation(other_mask, iterations=1)] = 255
            split_crops.append(Image.fromarray(arr))
        return split_crops

    boxes = _segment_region(0, height, 0, width)
    crops: list[Image.Image] = []
    for by0, by1, bx0, bx1 in boxes:
        bh, bw = by1 - by0, bx1 - bx0
        if bh < 10 or bw < 12 or bh > 240:
            continue
        crop_ink = int(seg_mask[by0:by1, bx0:bx1].sum())
        if crop_ink < 60 and (bw < 55 or bh < 35):
            continue
        if bw < 44 and bh < 46:
            continue
        if bh >= max(78, int(max_single_h * 1.15)):
            bimodal = _split_bimodal_vertical_components(by0, by1, bx0, bx1)
            if bimodal:
                crops.extend(bimodal)
                continue
        pad_y = max(4, min(14, int(bh * 0.16)))
        pad_x = max(12, min(20, int(bh * 0.28)))
        x0 = max(0, bx0 - pad_x)
        x1 = min(width, bx1 + pad_x)
        top = max(0, by0 - pad_y)
        bottom = min(height, by1 + pad_y)
        if (x1 - x0) < 12 or (bottom - top) < 10:
            continue
        crops.append(image.crop((x0, top, x1, bottom)))

    if not crops:
        return [], False

    truncated = len(crops) > limit
    return crops[:limit], truncated


def _assess_line_style(line_image: Image.Image) -> tuple[str, str, bool]:
    """Return (style, routing_reason, is_uncertain) for a line crop."""
    gray = np.asarray(ImageOps.grayscale(line_image), dtype=np.uint8)
    h, w = gray.shape
    if h < 12 or w < 20:
        return "printed", "short_or_tiny_crop", True

    bg = float(np.percentile(gray, 88))
    thresh = min(bg - 18.0, 220.0)
    mask = gray < thresh
    total_ink = int(mask.sum())
    if total_ink == 0:
        return "printed", "empty_ink_mask", True

    col_sums = mask.sum(axis=0)
    col_has_ink = col_sums > 0
    row_density = mask.sum(axis=1) / max(w, 1)

    gap_fraction = 1.0 - float(col_has_ink.mean())
    peak_ratio = float(row_density.max()) / max(float(row_density.mean()), 1e-5)
    ink_density = float(mask.mean())
    ys = np.arange(h, dtype=np.float32)[:, None]
    valid_cols = col_sums > 0
    centroid_std = (
        float(np.std((mask[:, valid_cols] * ys).sum(axis=0) / col_sums[valid_cols])) / max(h, 1)
        if int(valid_cols.sum()) > 8
        else 0.0
    )

    if h > 68 and gap_fraction < 0.28:
        return "handwritten", "tall_dense_strokes", True
    if gap_fraction < 0.19:
        return "handwritten", "connected_cursive_gaps", True
    if ink_density < 0.175 and centroid_std > 0.02:
        return "handwritten", "thin_variable_pen_strokes", True
    if peak_ratio < 1.55 and gap_fraction < 0.25:
        return "handwritten", "irregular_row_profile", True

    near_boundary = ink_density < 0.205 or gap_fraction < 0.24 or h >= 58
    reason = "printed_boundary_uncertain" if near_boundary else "clear_printed_profile"
    return "printed", reason, near_boundary


def classify_line_style(line_image: Image.Image) -> str:
    """Heuristically classify a cropped line as 'printed' or 'handwritten'."""
    style, _, _ = _assess_line_style(line_image)
    return style


@lru_cache(maxsize=2)
def _load_trocr_bundle(model_id: str) -> tuple[Any, Any]:
    """Lazily load a CPU TrOCR processor and VisionEncoderDecoderModel."""
    try:
        import torch
        from transformers import TrOCRProcessor, VisionEncoderDecoderModel
    except ImportError as exc:
        raise RuntimeError(
            "TrOCR dependencies (transformers, torch) are not installed."
        ) from exc

    try:
        processor = TrOCRProcessor.from_pretrained(
            model_id,
            local_files_only=settings.OCR_LOCAL_FILES_ONLY,
        )
        model = VisionEncoderDecoderModel.from_pretrained(
            model_id,
            local_files_only=settings.OCR_LOCAL_FILES_ONLY,
        )
        model.to(torch.device("cpu"))
        model.eval()
        return processor, model
    except ImportError as exc:
        raise RuntimeError(
            f"Missing tokenizer dependency while loading '{model_id}' "
            "(install 'sentencepiece' for trocr-small models)."
        ) from exc
    except ValueError as exc:
        if "sentencepiece" in str(exc).lower() or "tokenizer" in str(exc).lower():
            raise RuntimeError(
                f"Missing tokenizer dependency while loading '{model_id}' "
                "(install 'sentencepiece' for trocr-small models)."
            ) from exc
        raise
    except OSError as exc:
        raise RuntimeError(
            f"Unable to load Hugging Face OCR model '{model_id}' "
            "(check network access or local Hugging Face cache)."
        ) from exc
    except MemoryError as exc:
        raise RuntimeError(
            f"Insufficient memory to load OCR model '{model_id}' on CPU."
        ) from exc


def _infer_batch_with_trocr(
    line_images: list[Image.Image],
    model_id: str,
    batch_size: int = 4,
) -> list[tuple[str, float]]:
    """Run micro-batched TrOCR inference on CPU to reduce per-line generate overhead."""
    if not line_images:
        return []
    import torch

    with _model_lock:
        processor, model = _load_trocr_bundle(model_id)

    eos_token_id = getattr(model.config, "eos_token_id", None)
    max_tokens = max(16, min(48, int(settings.OCR_MAX_NEW_TOKENS)))
    results: list[tuple[str, float]] = []

    for start in range(0, len(line_images), max(1, batch_size)):
        chunk = line_images[start:start + batch_size]
        pixel_values = processor(images=chunk, return_tensors="pt").pixel_values
        with torch.no_grad():
            outputs = model.generate(
                pixel_values,
                max_new_tokens=max_tokens,
                output_scores=True,
                return_dict_in_generate=True,
            )

        decoded_list = processor.batch_decode(outputs.sequences, skip_special_tokens=True)
        scores_tuple = getattr(outputs, "scores", None)
        seqs = outputs.sequences

        for item_idx, text in enumerate(decoded_list):
            raw_score = 0.45
            if scores_tuple:
                step_probs: list[float] = []
                # outputs.sequences includes initial decoder start token at index 0
                gen_tokens = seqs[item_idx][1:] if seqs.shape[1] > 1 else seqs[item_idx]
                for step_i, step_logits in enumerate(scores_tuple):
                    if step_i < len(gen_tokens) and eos_token_id is not None and int(gen_tokens[step_i]) == eos_token_id:
                        break
                    probs = torch.softmax(step_logits[item_idx], dim=-1)
                    step_probs.append(float(probs.max().item()))
                if step_probs:
                    mean_prob = sum(step_probs) / len(step_probs)
                    raw_score = min(0.68, round(mean_prob * 0.75, 3))
            results.append((text.strip(), raw_score))

    return results


def _infer_line_with_trocr(line_image: Image.Image, model_id: str) -> tuple[str, float]:
    """Recognize a single cropped line image on CPU using TrOCR.

    Returns (text, uncalibrated_heuristic_score) where the score is strictly a
    token-probability proxy capped conservatively so it is never treated as calibrated.
    """
    return _infer_batch_with_trocr([line_image], model_id, batch_size=1)[0]


_DEFAULT_INFER_LINE = _infer_line_with_trocr


def _is_degenerate_ocr_text(text: str) -> bool:
    """Detect non-informative symbol loops or synthetic filler hallucinations."""
    s = text.strip()
    if not s:
        return True
    alnum = re.findall(r"[A-Za-z0-9]", s)
    if not alnum:
        return True
    compact = s.replace(" ", "")
    if len(compact) >= 4 and (len(alnum) / len(compact)) < 0.35:
        return True
    tokens = s.split()
    if len(tokens) >= 5 and len(set(tokens)) <= 2:
        return True
    if len(tokens) >= 4 and all(len(t) == 1 and t.isalpha() for t in tokens):
        return True
    return False


def _score_ocr_candidate(text: str, raw_score: float, style: str, is_handwritten_model: bool) -> float:
    """Compare HW vs PR candidates conservatively without trusting raw softmax scores blindly."""
    if _is_degenerate_ocr_text(text):
        return -1.0
    s = text.strip()
    tokens = s.split()
    score = raw_score
    has_clear_medical_tokens = bool(
        _MED_FORM_PREFIX_RE.match(s)
        or _REGIMEN_RE.search(s)
        or _DURATION_RE.search(s)
        or _STRENGTH_RE.search(s)
        or _DOSE_ADMIN_RE.search(s)
        or _FOOD_RE.search(s)
    )
    if has_clear_medical_tokens:
        score += 0.12
    single_char_ratio = sum(1 for t in tokens if len(t) <= 1) / max(len(tokens), 1)
    if single_char_ratio > 0.5 and len(tokens) >= 3:
        score -= 0.12
    if style == "handwritten" and is_handwritten_model and not has_clear_medical_tokens:
        score += 0.04
    return score


def _cluster_line_positions(projection: np.ndarray, min_val: int, min_dist: int = 20) -> list[int]:
    """Cluster 1D morphological line projection peaks into sorted line center coordinates."""
    idx = np.where(projection >= min_val)[0]
    if idx.size == 0:
        return []
    groups: list[int] = []
    cur = [int(idx[0])]
    for val in idx[1:]:
        v = int(val)
        if v - cur[-1] <= min_dist:
            cur.append(v)
        else:
            groups.append(int(round(float(np.mean(cur)))))
            cur = [v]
    groups.append(int(round(float(np.mean(cur)))))
    return groups


def _extract_table_structure(
    image: Image.Image,
) -> tuple[list[dict[str, Any]], tuple[int, int, int, int], Image.Image] | None:
    """Detect bordered prescription tables and extract clean per-cell RGB crops.

    Returns (rows_meta, table_bbox, grid_cleaned_image) when a real multi-row,
    multi-column table grid is detected; otherwise returns None so free-form
    line segmentation runs unchanged.
    """
    try:
        from scipy import ndimage
    except ImportError:
        return None

    gray = np.asarray(ImageOps.grayscale(image), dtype=np.uint8)
    h, w = gray.shape
    if h < 140 or w < 220:
        return None

    bg = float(np.percentile(gray, 90))
    mn = float(np.min(gray))
    if (bg - mn) < 25.0:
        return None

    ink_dark = gray < min(bg - max(28.0, (bg - mn) * 0.28), 192.0)

    # Dilate slightly orthogonal to line direction so mild paper tilt/curve stays connected
    ink_v7 = ndimage.binary_dilation(ink_dark, structure=np.ones((7, 1), dtype=bool))
    h_lines_mask = ndimage.binary_opening(
        ink_v7,
        structure=np.ones((1, max(90, int(w * 0.14))), dtype=bool),
    )
    ink_h7 = ndimage.binary_dilation(ink_dark, structure=np.ones((1, 7), dtype=bool))
    v_lines_mask = ndimage.binary_opening(
        ink_h7,
        structure=np.ones((max(70, int(h * 0.14)), 1), dtype=bool),
    )

    row_lines = _cluster_line_positions(h_lines_mask.sum(axis=1), max(120, int(w * 0.24)), min_dist=20)
    col_lines = _cluster_line_positions(v_lines_mask.sum(axis=0), max(80, int(h * 0.15)), min_dist=20)

    # Require at least 3 horizontal rows (>=2 bands) and 4 vertical lines (>=3 columns)
    if len(row_lines) < 3 or len(col_lines) < 4:
        return None

    table_bbox = (col_lines[0], row_lines[0], col_lines[-1], row_lines[-1])
    grid_mask = ndimage.binary_dilation(h_lines_mask | v_lines_mask, iterations=1)

    no_grid_arr = np.asarray(image).copy()
    no_grid_arr[grid_mask] = 250
    no_grid_img = Image.fromarray(no_grid_arr, mode="RGB")

    rows_meta: list[dict[str, Any]] = []
    for r_idx in range(len(row_lines) - 1):
        y0, y1 = row_lines[r_idx], row_lines[r_idx + 1]
        if (y1 - y0) < 20:
            continue
        cells: list[dict[str, Any]] = []
        for c_idx in range(len(col_lines) - 1):
            x0, x1 = col_lines[c_idx], col_lines[c_idx + 1]
            if (x1 - x0) < 20:
                continue

            # Tighter border-ink exclusion for small timing/strength/days boxes so border lines never trigger false hits
            pad_in = 6 if (x1 - x0) < 130 else 4
            cy0 = max(0, y0 + 4)
            cy1 = min(h, y1 - 4)
            cx0 = min(w - 1, x0 + pad_in)
            cx1 = min(w, x1 + (18 if (x1 - x0) > 150 else -pad_in))
            if (cy1 - cy0) < 12 or (cx1 - cx0) < 12:
                cells.append({"col_idx": c_idx, "crop": None})
                continue

            cell_ink = ink_dark[cy0:cy1, cx0:cx1] & (~grid_mask[cy0:cy1, cx0:cx1])
            # Strip any leftover horizontal ruling fragment inside cell (>= 36px wide, <= 4.5px thick)
            for ry in range(cell_ink.shape[0]):
                if int(cell_ink[ry].sum()) < 36:
                    continue
                pad = np.concatenate(([False], cell_ink[ry], [False]))
                df = np.diff(pad.astype(np.int8))
                for rs, re_ in zip(np.where(df == 1)[0], np.where(df == -1)[0]):
                    if (re_ - rs) >= 36:
                        ylo = max(0, ry - 4)
                        yhi = min(cell_ink.shape[0], ry + 5)
                        cols = np.linspace(rs, re_ - 1, num=8, dtype=int)
                        if float(np.median(cell_ink[ylo:yhi, cols].sum(axis=0))) <= 4.5:
                            cell_ink[ry, rs:re_] = False

            lbl, num = ndimage.label(cell_ink, structure=np.ones((3, 3), dtype=bool))
            if num == 0:
                cells.append({"col_idx": c_idx, "crop": None})
                continue

            slices = ndimage.find_objects(lbl)
            keep = np.zeros(num + 1, dtype=bool)
            cell_gray = gray[cy0:cy1, cx0:cx1]
            for k, sl in enumerate(slices, start=1):
                if sl is None:
                    continue
                comp_mask = lbl[sl] == k
                sz = int(comp_mask.sum())
                comp_x0 = cx0 + sl[1].start
                comp_ch = sl[0].stop - sl[0].start
                comp_cw = sl[1].stop - sl[1].start
                min_comp_gray = int(cell_gray[sl][comp_mask].min())
                is_tall_brace = comp_ch >= int((cy1 - cy0) * 0.72) and comp_cw <= 22
                is_tiny_border_speck = sz < 18 and (comp_x0 - x0 <= 10 or x1 - comp_x0 <= 10)
                if (
                    sz >= 12
                    and not is_tiny_border_speck
                    and comp_x0 < (x1 - 2)
                    and min_comp_gray <= min(bg - 38.0, 175.0)
                    and not is_tall_brace
                ):
                    keep[k] = True

            cell_ink = keep[lbl]
            min_cell_ink = 45 if (x1 - x0) < 130 else 32
            if int(cell_ink.sum()) < min_cell_ink:
                cells.append({"col_idx": c_idx, "crop": None})
                continue

            # If wide cell has an isolated far-left/right crease smudge (>65px gap), drop the tiny smudge cluster
            col_has = cell_ink.sum(axis=0) > 0
            if (cx1 - cx0) > 200 and np.any(col_has):
                c_runs: list[tuple[int, int]] = []
                in_r, r0, gap = False, 0, 0
                for ci in range(len(col_has)):
                    if col_has[ci]:
                        if not in_r:
                            in_r, r0 = True, ci
                        gap = 0
                    elif in_r:
                        gap += 1
                        if gap > 65:
                            c_runs.append((r0, ci - gap + 1))
                            in_r, gap = False, 0
                if in_r:
                    c_runs.append((r0, len(col_has)))
                if len(c_runs) > 1:
                    run_inks = [(rs, re_, int(cell_ink[:, rs:re_].sum())) for rs, re_ in c_runs]
                    max_ink = max(rk[2] for rk in run_inks)
                    for rs, re_, rk_ink in run_inks:
                        if rk_ink < max(45, int(max_ink * 0.18)):
                            cell_ink[:, rs:re_] = False
                    if int(cell_ink.sum()) < min_cell_ink:
                        cells.append({"col_idx": c_idx, "crop": None})
                        continue

            iy, ix = np.where(cell_ink)
            ty0 = max(0, cy0 + int(iy.min()) - 5)
            ty1 = min(h, cy0 + int(iy.max()) + 6)
            tx0 = max(0, cx0 + int(ix.min()) - 10)
            tx1 = min(w, cx0 + int(ix.max()) + 10)
            if (tx1 - tx0) < 10 or (ty1 - ty0) < 10:
                cells.append({"col_idx": c_idx, "crop": None})
                continue
            cells.append({"col_idx": c_idx, "crop": no_grid_img.crop((tx0, ty0, tx1, ty1))})

        rows_meta.append({"row_idx": r_idx, "y0": y0, "y1": y1, "cells": cells})

    if len(rows_meta) < 2:
        return None
    return rows_meta, table_bbox, no_grid_img


def _map_table_column_role(header_text: str) -> str | None:
    """Identify semantic column role from a printed table header cell."""
    low = re.sub(r"[^a-z0-9\s.]", " ", header_text.lower()).strip()
    if not low:
        return None
    if any(k in low for k in ("s.no", "sno", "sl", "serial")):
        return "serial"
    if any(k in low for k in ("medicine", "drug", "medication", "med", "capital letters", "item")):
        return "medicine"
    if any(k in low for k in ("strength", "dose", "dosage", "power", "mg")):
        return "strength"
    if any(k in low for k in ("day", "duration", "period")):
        return "days"
    if "morning" in low or "morn" in low:
        return "morning"
    if "afternoon" in low or "noon" in low:
        return "afternoon"
    if "evening" in low or "night" in low:
        return "evening"
    if any(k in low for k in ("advice", "instruct", "remark", "timing", "freq")):
        return "instructions"
    return None


def _run_table_aware_ocr(
    preprocessed: Image.Image,
) -> tuple[str, float | None, str, str | None, list[dict[str, Any]]] | None:
    """Run row-by-row, cell-by-cell TrOCR on table-based prescriptions."""
    extracted = _extract_table_structure(preprocessed)
    if extracted is None:
        return None

    rows_meta, table_bbox, _ = extracted
    diagnostics: list[dict[str, Any]] = []
    scores: list[float] = []
    used_printed = False
    used_handwritten = False
    model_errors: list[str] = []

    def _recognize_cell(crop: Image.Image, is_header: bool) -> tuple[str, float, str, str | None, str | None]:
        nonlocal used_printed, used_handwritten
        if is_header and settings.OCR_ENABLE_PRINTED_MODEL:
            try:
                txt, sc = _infer_line_with_trocr(crop, settings.OCR_PRINTED_MODEL)
                if txt and not _is_degenerate_ocr_text(txt) and sc >= 0.35:
                    used_printed = True
                    return txt, min(sc, 0.68), settings.OCR_PRINTED_MODEL, None, None
            except Exception as exc:
                model_errors.append(str(exc))

        hw_txt, hw_sc = "", 0.0
        pr_txt, pr_sc = "", 0.0
        if settings.OCR_ENABLE_HANDWRITTEN_MODEL:
            try:
                hw_txt, hw_sc = _infer_line_with_trocr(crop, settings.OCR_HANDWRITTEN_MODEL)
            except Exception as exc:
                model_errors.append(str(exc))
        if settings.OCR_ENABLE_PRINTED_MODEL:
            try:
                pr_txt, pr_sc = _infer_line_with_trocr(crop, settings.OCR_PRINTED_MODEL)
            except Exception as exc:
                model_errors.append(str(exc))

        hw_rank = _score_ocr_candidate(hw_txt, hw_sc, "handwritten", True) if hw_txt else -1.0
        pr_rank = _score_ocr_candidate(pr_txt, pr_sc, "printed", False) if pr_txt else -1.0

        # Prefer non-degenerate printed output when handwritten model produces English filler
        if pr_rank >= hw_rank and pr_txt and not _is_degenerate_ocr_text(pr_txt):
            used_printed = True
            return pr_txt, min(pr_sc, 0.68), settings.OCR_PRINTED_MODEL, hw_txt or None, settings.OCR_HANDWRITTEN_MODEL
        if hw_txt and not _is_degenerate_ocr_text(hw_txt):
            used_handwritten = True
            return hw_txt, min(hw_sc, 0.55), settings.OCR_HANDWRITTEN_MODEL, pr_txt or None, settings.OCR_PRINTED_MODEL
        if pr_txt and not _is_degenerate_ocr_text(pr_txt):
            used_printed = True
            return pr_txt, min(pr_sc, 0.68), settings.OCR_PRINTED_MODEL, None, None
        return "", 0.0, settings.OCR_HANDWRITTEN_MODEL, None, None

    # Identify column roles from top 1-2 header rows
    col_roles: dict[int, str] = {}
    header_end_row_idx = 0
    for idx, row in enumerate(rows_meta[:2]):
        row_roles_found = 0
        for cell in row["cells"]:
            crop = cell["crop"]
            if crop is None:
                continue
            txt, sc, mdl, alt_txt, _ = _recognize_cell(crop, is_header=True)
            role = _map_table_column_role(txt) or (_map_table_column_role(alt_txt) if alt_txt else None)
            if role:
                col_roles[cell["col_idx"]] = role
                row_roles_found += 1
        if row_roles_found >= 1:
            header_end_row_idx = idx + 1

    # Fallback positional heuristic if header icons/creases obscured some column labels
    num_cols = max((len(r["cells"]) for r in rows_meta), default=0)
    if "medicine" not in col_roles.values() and num_cols >= 4:
        col_roles.setdefault(0, "serial")
        col_roles.setdefault(1, "medicine")
        col_roles.setdefault(2, "strength")
        col_roles.setdefault(3, "days")
        if num_cols >= 6:
            col_roles.setdefault(4, "morning")
            col_roles.setdefault(5, "afternoon")
        if num_cols >= 7:
            col_roles.setdefault(6, "evening")

    output_lines: list[str] = []
    diag_idx = 1

    # Also read non-table header/footer regions outside table_bbox (e.g., Doctor:, Date:, Follow up advice:)
    w, h = preprocessed.size
    _, ty0, _, ty1 = table_bbox
    extra_regions: list[tuple[str, Image.Image]] = []
    if ty0 > 30:
        extra_regions.append(("top", preprocessed.crop((0, 0, w, max(1, ty0 - 4)))))
    if (h - ty1) > 35:
        extra_regions.append(("bottom", preprocessed.crop((0, min(h - 1, ty1 + 4), w, h))))

    for pos, region_img in extra_regions:
        if pos == "top":
            reg_crops, _ = segment_text_lines(region_img, max_lines=8)
            for rc in reg_crops:
                txt, sc, mdl, alt_txt, alt_mdl = _recognize_cell(rc, is_header=True)
                if txt:
                    output_lines.append(txt)
                    scores.append(sc)
                    diagnostics.append(
                        {
                            "line_index": diag_idx,
                            "style_guess": "printed",
                            "routing_reason": "table_header_region",
                            "uncertain": True,
                            "model_used": mdl,
                            "score": sc,
                            "text": txt,
                            "alternate_model": alt_mdl,
                            "alternate_text": alt_txt,
                            "alternate_score": None,
                        }
                    )
                    diag_idx += 1

    # Process table data rows sequentially
    data_row_num = 0
    for row in rows_meta[header_end_row_idx:]:
        row_parts: list[str] = []
        has_content_beyond_serial = False
        for cell in row["cells"]:
            crop = cell["crop"]
            if crop is None:
                continue
            role = col_roles.get(cell["col_idx"], f"col{cell['col_idx']}")
            txt, sc, mdl, alt_txt, alt_mdl = _recognize_cell(crop, is_header=(role == "serial"))
            if not txt:
                continue
            if role == "serial" and re.fullmatch(r"\d{1,2}", txt.strip()):
                row_parts.append(f"S.no: {txt.strip()}")
                continue
            has_content_beyond_serial = True
            label = {
                "medicine": "Medicine",
                "strength": "Strength",
                "days": "Days",
                "morning": "Morning",
                "afternoon": "Afternoon",
                "evening": "Evening",
                "instructions": "Instructions",
            }.get(role, role.capitalize())
            row_parts.append(f"{label}: {txt}")
            scores.append(sc)
            diagnostics.append(
                {
                    "line_index": diag_idx,
                    "style_guess": "handwritten",
                    "routing_reason": f"table_cell_{role}",
                    "uncertain": True,
                    "model_used": mdl,
                    "score": sc,
                    "text": f"{label}: {txt}",
                    "alternate_model": alt_mdl,
                    "alternate_text": alt_txt,
                    "alternate_score": None,
                }
            )
            diag_idx += 1

        if has_content_beyond_serial and row_parts:
            data_row_num += 1
            output_lines.append(f"Row {data_row_num} | " + " | ".join(row_parts))

    for pos, region_img in extra_regions:
        if pos == "bottom":
            reg_crops, _ = segment_text_lines(region_img, max_lines=10)
            for rc in reg_crops:
                txt, sc, mdl, alt_txt, alt_mdl = _recognize_cell(rc, is_header=False)
                if txt:
                    output_lines.append(txt)
                    scores.append(sc)
                    diagnostics.append(
                        {
                            "line_index": diag_idx,
                            "style_guess": "handwritten",
                            "routing_reason": "table_footer_region",
                            "uncertain": True,
                            "model_used": mdl,
                            "score": sc,
                            "text": txt,
                            "alternate_model": alt_mdl,
                            "alternate_text": alt_txt,
                            "alternate_score": None,
                        }
                    )
                    diag_idx += 1

    combined = "\n".join(output_lines).strip()
    if not combined:
        return None
    mean_score = round(sum(scores) / len(scores), 3) if scores else None
    method = (
        "trocr_hybrid_table"
        if (used_printed and used_handwritten)
        else ("trocr_handwritten_table" if used_handwritten else "trocr_printed_table")
    )
    return (
        combined,
        mean_score,
        method,
        "Table-structured OCR output is uncalibrated; verify every medicine, strength, and duration manually.",
        diagnostics,
    )


def _run_hybrid_ocr_with_diagnostics(
    image: Image.Image,
) -> tuple[str, float | None, str, str | None, list[dict[str, Any]]]:
    """Run line-segmented CPU TrOCR routing with dual-model check and line diagnostics."""
    if not settings.OCR_ENABLE_HYBRID:
        return "", None, "disabled", "Hybrid OCR is disabled by configuration.", []

    if not settings.OCR_ENABLE_PRINTED_MODEL and not settings.OCR_ENABLE_HANDWRITTEN_MODEL:
        return "", None, "disabled", "Both printed and handwritten OCR models are disabled.", []

    try:
        preprocessed = preprocess_image(image)
        if _DEFAULT_INFER_LINE is _infer_line_with_trocr:
            table_result = _run_table_aware_ocr(preprocessed)
            if table_result is not None:
                return table_result
        lines, truncated = segment_text_lines(preprocessed)
    except MemoryError:
        return "", None, "failed", "Insufficient memory while preprocessing image for OCR.", []
    except Exception:
        return "", None, "failed", "Unable to preprocess image for OCR.", []

    if not lines:
        return "", None, "failed", "No readable text lines detected in this image.", []

    recognized_lines: list[str] = []
    scores: list[float] = []
    diagnostics: list[dict[str, Any]] = []
    used_printed = False
    used_handwritten = False
    model_errors: list[str] = []

    # Build per-line routing specs. Note: single-item autoregressive CPU decoding exits
    # immediately upon EOS (8-14 tokens) rather than padding to the batch maximum (48+ tokens).
    line_specs: list[dict[str, Any]] = []
    for line_idx, line_crop in enumerate(lines, start=1):
        style, routing_reason, is_uncertain = _assess_line_style(line_crop)
        primary_is_handwritten = style == "handwritten"
        if primary_is_handwritten and settings.OCR_ENABLE_HANDWRITTEN_MODEL:
            primary_id = settings.OCR_HANDWRITTEN_MODEL
            fallback_id = settings.OCR_PRINTED_MODEL if settings.OCR_ENABLE_PRINTED_MODEL else None
        elif settings.OCR_ENABLE_PRINTED_MODEL:
            primary_id = settings.OCR_PRINTED_MODEL
            fallback_id = settings.OCR_HANDWRITTEN_MODEL if settings.OCR_ENABLE_HANDWRITTEN_MODEL else None
        else:
            primary_id = settings.OCR_HANDWRITTEN_MODEL
            fallback_id = None
        line_specs.append(
            {
                "line_idx": line_idx,
                "crop": line_crop,
                "style": style,
                "routing_reason": routing_reason,
                "is_uncertain": is_uncertain,
                "primary_id": primary_id,
                "fallback_id": fallback_id,
                "primary_text": "",
                "primary_score": 0.0,
                "primary_error": None,
                "alt_text": None,
                "alt_score": None,
                "alt_error": None,
            }
        )

    # Pass 1: Primary TrOCR pass (sorted by model_id for better CPU weight-cache locality)
    ordered_primary = sorted(line_specs, key=lambda s: s["primary_id"])
    for spec in ordered_primary:
        try:
            spec["primary_text"], spec["primary_score"] = _infer_line_with_trocr(spec["crop"], spec["primary_id"])
        except RuntimeError as exc:
            spec["primary_error"] = str(exc)
        except MemoryError:
            return (
                "",
                None,
                "failed",
                "CPU memory limit reached while running TrOCR inference.",
                diagnostics,
            )

    # Pass 2: Alternate-model check only when primary output is missing, degenerate,
    # clearly low-confidence, or uncertain without a clean medical pattern.
    alt_candidates: list[dict[str, Any]] = []
    for spec in line_specs:
        fallback_id = spec["fallback_id"]
        if not fallback_id:
            continue
        if spec["primary_error"] is not None:
            alt_candidates.append(spec)
            continue
        primary_text = spec["primary_text"]
        primary_score = spec["primary_score"]
        primary_degen = _is_degenerate_ocr_text(primary_text)
        has_clear_pattern = bool(
            _MED_FORM_PREFIX_RE.match(primary_text)
            or _STRENGTH_RE.search(primary_text)
            or _REGIMEN_RE.search(primary_text)
            or _DURATION_RE.search(primary_text)
        )
        should_check_alt = (
            not primary_text
            or primary_degen
            or primary_score < settings.OCR_LOW_CONFIDENCE_THRESHOLD
            or (spec["is_uncertain"] and not has_clear_pattern and primary_score < 0.62)
        )
        if should_check_alt:
            alt_candidates.append(spec)

    if alt_candidates:
        for spec in sorted(alt_candidates, key=lambda s: s["fallback_id"] or ""):
            try:
                spec["alt_text"], spec["alt_score"] = _infer_line_with_trocr(spec["crop"], spec["fallback_id"])
            except RuntimeError as exc:
                spec["alt_error"] = str(exc)
            except MemoryError:
                return (
                    "",
                    None,
                    "failed",
                    "CPU memory limit reached while running TrOCR inference.",
                    diagnostics,
                )

    for spec in line_specs:
        if spec["primary_error"]:
            model_errors.append(spec["primary_error"])
        if spec["alt_error"]:
            model_errors.append(spec["alt_error"])

        primary_id = spec["primary_id"]
        fallback_id = spec["fallback_id"]
        style = spec["style"]
        routing_reason = spec["routing_reason"]
        is_uncertain = spec["is_uncertain"]

        if spec["primary_error"] is not None:
            alt_text = spec["alt_text"]
            alt_score = spec["alt_score"]
            if fallback_id and alt_text and not _is_degenerate_ocr_text(alt_text) and alt_score is not None:
                recognized_lines.append(alt_text)
                capped = min(alt_score, 0.55 if fallback_id == settings.OCR_HANDWRITTEN_MODEL else 0.68)
                scores.append(capped)
                if fallback_id == settings.OCR_HANDWRITTEN_MODEL:
                    used_handwritten = True
                else:
                    used_printed = True
                diagnostics.append(
                    {
                        "line_index": spec["line_idx"],
                        "style_guess": style,
                        "routing_reason": f"{routing_reason}_fallback_after_error",
                        "uncertain": True,
                        "model_used": fallback_id,
                        "score": capped,
                        "text": alt_text,
                        "alternate_model": primary_id,
                        "alternate_text": None,
                        "alternate_score": None,
                    }
                )
            continue

        chosen_id = primary_id
        chosen_text = spec["primary_text"]
        chosen_score = spec["primary_score"]
        alt_model_used: str | None = None
        alt_text_recorded: str | None = spec["alt_text"]
        alt_score_recorded: float | None = spec["alt_score"]

        if fallback_id and alt_text_recorded is not None and alt_score_recorded is not None:
            alt_model_used = fallback_id
            prim_rank = _score_ocr_candidate(
                chosen_text,
                chosen_score,
                style,
                primary_id == settings.OCR_HANDWRITTEN_MODEL,
            )
            alt_rank = _score_ocr_candidate(
                alt_text_recorded,
                alt_score_recorded,
                style,
                fallback_id == settings.OCR_HANDWRITTEN_MODEL,
            )
            if alt_rank > prim_rank and not _is_degenerate_ocr_text(alt_text_recorded):
                alt_text_prev = chosen_text
                alt_score_prev = chosen_score
                chosen_id = fallback_id
                chosen_text = alt_text_recorded
                chosen_score = alt_score_recorded
                alt_model_used = primary_id
                alt_text_recorded = alt_text_prev
                alt_score_recorded = alt_score_prev

        if chosen_text and not _is_degenerate_ocr_text(chosen_text):
            recognized_lines.append(chosen_text)
            capped = min(chosen_score, 0.55 if chosen_id == settings.OCR_HANDWRITTEN_MODEL else 0.68)
            scores.append(capped)
            if chosen_id == settings.OCR_HANDWRITTEN_MODEL:
                used_handwritten = True
            else:
                used_printed = True

            diagnostics.append(
                {
                    "line_index": spec["line_idx"],
                    "style_guess": style,
                    "routing_reason": routing_reason,
                    "uncertain": is_uncertain,
                    "model_used": chosen_id,
                    "score": capped,
                    "text": chosen_text,
                    "alternate_model": alt_model_used,
                    "alternate_text": alt_text_recorded if alt_text_recorded != chosen_text else None,
                    "alternate_score": alt_score_recorded if alt_text_recorded != chosen_text else None,
                }
            )

    combined = "\n".join(recognized_lines).strip()
    mean_score = round(sum(scores) / len(scores), 3) if scores else None

    if not combined:
        err_note = model_errors[0] if model_errors else "No readable text detected by TrOCR."
        return "", mean_score, "failed", err_note, diagnostics

    if used_printed and used_handwritten:
        method = "trocr_hybrid"
    elif used_handwritten:
        method = "trocr_handwritten"
    else:
        method = "trocr_printed"

    notes: list[str] = []
    if truncated:
        notes.append(
            f"Line count capped at {settings.OCR_MAX_LINES_PER_PAGE} lines for CPU safety; verify the full image."
        )
    if used_handwritten:
        notes.append("Handwritten OCR score is uncalibrated; verify every medicine and dosage manually.")
    elif diagnostics and any(d.get("uncertain") for d in diagnostics):
        notes.append("Uncertain line styling checked against both OCR models; verify extracted text manually.")

    return combined, mean_score, method, (" ".join(notes) if notes else None), diagnostics


def run_hybrid_ocr_on_image(
    image: Image.Image,
) -> tuple[str, float | None, str, str | None]:
    """Run line-segmented CPU TrOCR routing (printed + handwritten) on an image.

    Returns (text, heuristic_score, method_label, note).
    """
    combined, mean_score, method, note, _ = _run_hybrid_ocr_with_diagnostics(image)
    return combined, mean_score, method, note


def extract_text_from_document(
    file_path: Path,
    mime_type: str,
    stage_callback: Callable[[str], None] | None = None,
) -> tuple[list[OCRPageResult], str, str | None]:
    """Extract text page-by-page from a native PDF, scanned PDF, or image.

    Returns (pages, combined_text, fatal_error_message).
    """
    if not file_path.is_file():
        return [], "", "Stored prescription document could not be located."

    if stage_callback:
        stage_callback("preparing_document")

    pages: list[OCRPageResult] = []

    if mime_type == "application/pdf":
        try:
            with pymupdf.open(file_path) as pdf_doc:
                if pdf_doc.page_count == 0:
                    return [], "", "PDF document contains no readable pages."

                dpi = max(150, min(350, int(settings.OCR_PDF_DPI)))
                for index in range(pdf_doc.page_count):
                    if stage_callback:
                        stage_callback("extracting_text")
                    page = pdf_doc.load_page(index)
                    page_num = index + 1
                    native_text = (page.get_text("text") or "").strip()

                    if len("".join(native_text.split())) >= _MIN_NATIVE_PDF_CHARS:
                        pages.append(
                            OCRPageResult(
                                page_number=page_num,
                                text=native_text,
                                method="pdf_text",
                                confidence=0.95,
                                note=None,
                                diagnostics=[],
                            )
                        )
                        continue

                    # Scanned PDF page: skip heavy local TrOCR when disabled in low-memory mode
                    if not settings.is_local_trocr_enabled:
                        pages.append(
                            OCRPageResult(
                                page_number=page_num,
                                text="",
                                method="manual_review_required",
                                confidence=None,
                                note=(
                                    "Scanned image OCR (TrOCR) is disabled in low-memory production mode. "
                                    "Please upload a digital PDF with selectable text or enter the medicine details manually."
                                ),
                                diagnostics=[],
                            )
                        )
                        continue

                    # Scanned PDF page: rasterize and run No-Tesseract Hybrid TrOCR
                    pix = page.get_pixmap(dpi=dpi)
                    img_bytes = pix.tobytes("png")
                    with Image.open(io.BytesIO(img_bytes)) as page_img:
                        ocr_text, ocr_conf, method, note, diag = _run_hybrid_ocr_with_diagnostics(page_img)

                    pages.append(
                        OCRPageResult(
                            page_number=page_num,
                            text=ocr_text,
                            method=method if ocr_text else "failed",
                            confidence=ocr_conf,
                            note=note,
                            diagnostics=diag,
                        )
                    )
        except Exception as exc:
            logger.warning("PDF extraction error (%s).", type(exc).__name__)
            return [], "", "Unable to process PDF document."
    else:
        if stage_callback:
            stage_callback("extracting_text")
        if not settings.is_local_trocr_enabled:
            pages.append(
                OCRPageResult(
                    page_number=1,
                    text="",
                    method="manual_review_required",
                    confidence=None,
                    note=(
                        "Scanned image OCR (TrOCR) is disabled in low-memory production mode. "
                        "Please upload a digital PDF with selectable text or enter the medicine details manually."
                    ),
                    diagnostics=[],
                )
            )
        else:
            try:
                with Image.open(file_path) as img:
                    ocr_text, ocr_conf, method, note, diag = _run_hybrid_ocr_with_diagnostics(img)
            except Exception:
                return [], "", "Unable to open or preprocess image document."

            pages.append(
                OCRPageResult(
                    page_number=1,
                    text=ocr_text,
                    method=method if ocr_text else "failed",
                    confidence=ocr_conf,
                    note=note,
                    diagnostics=diag,
                )
            )

    combined_text = "\n\n".join(
        f"--- Page {p.page_number} ---\n{p.text}" for p in pages if p.text.strip()
    ).strip()

    if not combined_text:
        first_note = next((p.note for p in pages if p.note), None)
        return (
            pages,
            "",
            first_note or "No readable text could be extracted from this document.",
        )

    return pages, combined_text, None


def redact_pii_for_llm(text: str) -> str:
    """Redact personal patient identifiers before optional third-party LLM structuring.

    Strips labeled patient/contact/ID lines, email addresses, and phone numbers
    while preserving prescription drug lines, dates, and prescriber titles.
    """
    redacted = _PII_LABELED_LINE_RE.sub(r"\1[REDACTED_PII]", text)
    redacted = _PII_EMAIL_RE.sub("[REDACTED_EMAIL]", redacted)
    redacted = _PII_PHONE_RE.sub("[REDACTED_PHONE]", redacted)
    return redacted


def _field(
    value: str | None,
    source_text: str | None = None,
    confidence: float | None = None,
    force_needs_review: bool = False,
) -> ExtractedField:
    if value is None or not value.strip():
        return ExtractedField(
            value=None,
            source_text=source_text,
            confidence=None,
            review_status=FieldReviewStatus.NEEDS_REVIEW,
        )
    status = (
        FieldReviewStatus.NEEDS_REVIEW
        if force_needs_review or confidence is None or confidence < 0.7
        else FieldReviewStatus.EXTRACTED
    )
    return ExtractedField(
        value=value.strip(),
        source_text=source_text.strip() if source_text else None,
        confidence=confidence,
        review_status=status,
    )


def _normalize_duration_value(raw_dur: str) -> tuple[str, int | None]:
    """Return (normalized_duration_label, duration_days) keeping quantities intact."""
    m = re.search(r"(\d+)\s*(day|days|wk|wks|week|weeks|mo|month|months)", raw_dur, re.IGNORECASE)
    if not m:
        return raw_dur.strip(), None
    qty = int(m.group(1))
    unit_raw = m.group(2).lower()
    if unit_raw.startswith("wk") or unit_raw.startswith("week"):
        unit_label = "week" if qty == 1 else "weeks"
        return f"{qty} {unit_label}", qty * 7
    if unit_raw.startswith("mo"):
        unit_label = "month" if qty == 1 else "months"
        return f"{qty} {unit_label}", qty * 30
    unit_label = "day" if qty == 1 else "days"
    return f"{qty} {unit_label}", qty


def _interpret_frequency_pattern(pattern: str) -> tuple[str, str | None, str | None, str | None]:
    """Map unambiguous M-A-E pattern into (human_readable, morning, afternoon, evening)."""
    parts = [p.strip() for p in pattern.split("-")]
    if len(parts) != 3:
        return pattern, None, None, None
    m_dose, a_dose, e_dose = parts
    active_slots: list[str] = []
    if m_dose != "0":
        active_slots.append("Morning")
    if a_dose != "0":
        active_slots.append("Afternoon")
    if e_dose != "0":
        active_slots.append("Evening")

    has_half = "1/2" in (m_dose, a_dose, e_dose)
    if not active_slots:
        return pattern, m_dose, a_dose, e_dose
    if has_half:
        human = f"Half dose in {' and '.join(s.lower() for s in active_slots)}"
    elif len(active_slots) == 1:
        human = f"Once daily ({active_slots[0]})"
    elif len(active_slots) == 2 and m_dose != "0" and e_dose != "0":
        human = "Twice daily (Morning and evening)"
    elif len(active_slots) == 3:
        human = "Three times daily (Morning, afternoon and evening)"
    else:
        human = " and ".join(active_slots)
    return human, m_dose, a_dose, e_dose


def _interpret_textual_frequency(freq_text: str) -> str:
    low = freq_text.strip().lower()
    mapping = {
        "od": "Once daily",
        "qd": "Once daily",
        "once daily": "Once daily",
        "once a day": "Once daily",
        "bd": "Twice daily",
        "bid": "Twice daily",
        "twice daily": "Twice daily",
        "twice a day": "Twice daily",
        "tds": "Three times daily",
        "tid": "Three times daily",
        "thrice daily": "Three times daily",
        "three times daily": "Three times daily",
        "three times a day": "Three times daily",
        "qid": "Four times daily",
        "four times daily": "Four times daily",
        "four times a day": "Four times daily",
        "hs": "At bedtime",
        "at bedtime": "At bedtime",
        "prn": "As needed",
        "as needed": "As needed",
    }
    if low in mapping:
        return mapping[low]
    return freq_text.strip().capitalize() if low.startswith("every") else freq_text.strip()


def _detect_medicine_form(line_text: str) -> str | None:
    fm = _FORM_HINT_RE.match(line_text)
    if fm:
        key = fm.group(1).strip(" .:-").lower()
        return _FORM_NORMALIZATION.get(key)
    for tok, normalized in _FORM_NORMALIZATION.items():
        if len(tok) >= 3 and re.search(rf"\b{tok}\b", line_text, re.IGNORECASE):
            return normalized
    return None


def parse_prescription_text(
    full_text: str,
    overall_confidence: float | None = None,
    from_uncalibrated_ocr: bool = False,
) -> PrescriptionExtraction:
    """Conservatively parse clearly labeled prescription fields from OCR text.

    Never guesses unclear medicine names or infers missing dosages.
    """
    warnings: list[str] = []
    if not full_text.strip():
        return PrescriptionExtraction(
            requires_manual_review=True,
            warnings=["No readable OCR text available for structured extraction."],
        )

    base_conf = overall_confidence if overall_confidence is not None else 0.5
    lines = [
        ln.strip()
        for ln in full_text.splitlines()
        if ln.strip() and not ln.strip().startswith("--- Page ")
    ]

    # 1. Extract prescription date
    date_field = _field(None)
    text_date_match = _DATE_TEXT_RE.search(full_text) or _DATE_MDY_TEXT_RE.search(full_text)
    if text_date_match:
        raw_date = text_date_match.group(0).strip()
        iso_date = _normalize_date_to_iso(raw_date)
        date_field = _field(
            value=iso_date or raw_date,
            source_text=raw_date,
            confidence=min(base_conf, 0.85),
            force_needs_review=from_uncalibrated_ocr,
        )
    else:
        num_date_match = _DATE_NUMERIC_RE.search(full_text)
        if num_date_match:
            raw_date = num_date_match.group(1).strip()
            iso_date = _normalize_date_to_iso(raw_date)
            date_field = _field(
                value=iso_date or raw_date,
                source_text=num_date_match.group(0).strip(),
                confidence=min(base_conf, 0.85),
                force_needs_review=from_uncalibrated_ocr,
            )

    # 2. Extract prescribing doctor
    doctor_field = _field(None)
    doctor_match = _DOCTOR_RE.search(full_text)
    if doctor_match:
        doctor_field = _field(
            value=doctor_match.group(1).strip(),
            source_text=doctor_match.group(0).strip(),
            confidence=min(base_conf, 0.8),
            force_needs_review=from_uncalibrated_ocr,
        )
    else:
        for idx, line in enumerate(lines):
            if _SIGNATURE_LABEL_RE.search(line) and idx > 0:
                candidate = (
                    lines[idx - 2]
                    if idx >= 2 and re.search(r"\b(MD|DO|USN|USNR|USWR|LCDR|CAPT|MAJ|NP|PA)\b", lines[idx - 1], re.IGNORECASE)
                    else lines[idx - 1]
                )
                cleaned_doc = candidate.strip(" {}[]|")
                if len(cleaned_doc) >= 3 and any(ch.isalpha() for ch in cleaned_doc):
                    doctor_field = ExtractedField(
                        value=cleaned_doc,
                        source_text=candidate,
                        confidence=min(base_conf, 0.5),
                        review_status=FieldReviewStatus.NEEDS_REVIEW,
                    )
                    warnings.append(
                        "Prescribing doctor was auto-detected near the signature line; please verify spelling."
                    )
                    break

    # 3. Extract Signa / dosage instruction lines if present
    signa_lines: list[str] = []
    in_signa = False
    for line in lines:
        inline_sig = _SIGNA_INLINE_RE.match(line)
        if inline_sig:
            signa_lines.append(inline_sig.group(1).strip())
            continue
        if _SIGNA_START_RE.match(line):
            in_signa = True
            continue
        if in_signa:
            if _INSCRIPTION_END_RE.match(line):
                in_signa = False
                continue
            signa_lines.append(line)
    combined_signa = " ".join(signa_lines).strip() or None

    # 3b. Extract structured table rows (Row N | Medicine: ... | Strength: ... | Days: ...)
    medicines: list[ExtractedMedicineItem] = []
    table_row_re = re.compile(r"^Row\s+\d+\s*\|", re.IGNORECASE)
    for line in lines:
        if not table_row_re.match(line):
            continue
        cols: dict[str, str] = {}
        for part in line.split("|")[1:]:
            if ":" not in part:
                continue
            k, v = part.split(":", 1)
            cols[k.strip().lower()] = v.strip()

        raw_med_cell = cols.get("medicine", "").strip()
        if not raw_med_cell or sum(1 for c in raw_med_cell if c.isalpha()) < 2:
            continue

        med_form = _detect_medicine_form(raw_med_cell)
        pref_m = _MED_FORM_PREFIX_RE.match(raw_med_cell)
        clean_name = pref_m.group(1).strip(" :-.,;!'\"") if pref_m else raw_med_cell.strip(" :-.,;!'\"")
        if not clean_name:
            clean_name = raw_med_cell

        raw_strength = cols.get("strength", "").strip()
        st_m = _STRENGTH_RE.search(raw_strength) if raw_strength else None
        strength_val = st_m.group(1).strip() if st_m else (raw_strength if raw_strength and re.search(r"\d", raw_strength) else None)
        if strength_val is None:
            inline_st = _STRENGTH_RE.search(clean_name)
            if inline_st:
                strength_val = inline_st.group(1).strip()
                clean_name = clean_name[:inline_st.start()].strip(" :-.,;!'\"") or clean_name

        raw_days = cols.get("days", "").strip()
        dur_val: str | None = None
        dur_src: str | None = raw_days or None
        dur_days: int | None = None
        if raw_days:
            dm = _DURATION_RE.search(raw_days)
            if dm:
                dur_val, dur_days = _normalize_duration_value(dm.group(1))
            elif re.match(r"^\d+\s*[a-z]*$", raw_days, re.IGNORECASE):
                # Preserve ambiguous cell text (e.g., partial '3da') without inventing unit unless clear
                dur_src = raw_days

        m_cell = cols.get("morning", "").strip()
        a_cell = cols.get("afternoon", "").strip()
        e_cell = cols.get("evening", "").strip()
        freq_pat_val: str | None = None
        freq_val: str | None = None
        m_dose_v: str | None = None
        a_dose_v: str | None = None
        e_dose_v: str | None = None
        if any((m_cell, a_cell, e_cell)):
            def _norm_slot(v: str) -> str | None:
                if not v:
                    return "0"
                low = v.lower().strip()
                if low in ("0", "-", "no", "nil"):
                    return "0"
                if low in ("1", "yes", "y", "✓", "x", "i", "l") or re.match(r"^(?:1/2|\d+)$", low):
                    return "1" if low in ("yes", "y", "✓", "x", "i", "l") else low
                return None

            ms, as_, es = _norm_slot(m_cell), _norm_slot(a_cell), _norm_slot(e_cell)
            if ms is not None and as_ is not None and es is not None and any(x != "0" for x in (ms, as_, es)):
                freq_pat_val = f"{ms}-{as_}-{es}"
                freq_val, m_dose_v, a_dose_v, e_dose_v = _interpret_frequency_pattern(freq_pat_val)

        raw_inst = cols.get("instructions", "").strip() or None
        food_m = _FOOD_RE.search(raw_inst) if raw_inst else None
        dose_m = _DOSE_ADMIN_RE.search(raw_inst or raw_med_cell)

        calc_start_v: str | None = None
        calc_end_v: str | None = None
        if date_field.value and dur_days is not None and dur_days >= 1:
            try:
                ps = date.fromisoformat(date_field.value)
                calc_start_v = ps.isoformat()
                calc_end_v = (ps + timedelta(days=dur_days - 1)).isoformat()
            except ValueError:
                pass

        dur_qty_str: str | None = None
        dur_unit_str: str | None = None
        if dur_val:
            parts_d = dur_val.split(" ", 1)
            if len(parts_d) == 2:
                dur_qty_str, dur_unit_str = parts_d[0], parts_d[1]

        medicines.append(
            ExtractedMedicineItem(
                medicine_name=_field(clean_name, source_text=raw_med_cell, confidence=min(base_conf, 0.55), force_needs_review=True),
                medicine_form=_field(med_form, source_text=raw_med_cell if med_form else None, confidence=min(base_conf, 0.6) if med_form else None, force_needs_review=True),
                strength=_field(strength_val, source_text=raw_strength or None, confidence=min(base_conf, 0.55) if strength_val else None, force_needs_review=True),
                dose_per_administration=_field(dose_m.group(1).strip() if dose_m else None, source_text=dose_m.group(0) if dose_m else None, confidence=min(base_conf, 0.6) if dose_m else None, force_needs_review=True),
                dosage_instructions=_field(raw_inst, source_text=raw_inst, confidence=min(base_conf, 0.5) if raw_inst else None, force_needs_review=True),
                food_instructions=_field(food_m.group(1) if food_m else None, source_text=food_m.group(0) if food_m else None, confidence=min(base_conf, 0.6) if food_m else None, force_needs_review=True),
                frequency_pattern=_field(freq_pat_val, source_text=f"M:{m_cell} A:{a_cell} E:{e_cell}" if freq_pat_val else None, confidence=min(base_conf, 0.6) if freq_pat_val else None, force_needs_review=True),
                frequency=_field(freq_val, source_text=f"M:{m_cell} A:{a_cell} E:{e_cell}" if freq_val else None, confidence=min(base_conf, 0.6) if freq_val else None, force_needs_review=True),
                morning_dose=_field(m_dose_v, confidence=min(base_conf, 0.6) if m_dose_v else None, force_needs_review=True),
                afternoon_dose=_field(a_dose_v, confidence=min(base_conf, 0.6) if a_dose_v else None, force_needs_review=True),
                evening_dose=_field(e_dose_v, confidence=min(base_conf, 0.6) if e_dose_v else None, force_needs_review=True),
                duration=_field(dur_val, source_text=dur_src, confidence=min(base_conf, 0.6) if dur_val else None, force_needs_review=True),
                duration_value=_field(dur_qty_str, source_text=dur_src if dur_qty_str else None, confidence=min(base_conf, 0.6) if dur_qty_str else None, force_needs_review=True),
                duration_unit=_field(dur_unit_str, source_text=dur_src if dur_unit_str else None, confidence=min(base_conf, 0.6) if dur_unit_str else None, force_needs_review=True),
                start_date=_field(calc_start_v, source_text=date_field.source_text if calc_start_v else None, confidence=min(base_conf, 0.6) if calc_start_v else None, force_needs_review=True),
                end_date=_field(calc_end_v, source_text=f"{calc_start_v} + {dur_val}" if calc_end_v else None, confidence=min(base_conf, 0.6) if calc_end_v else None, force_needs_review=True),
                raw_prescription_text=line,
                needs_review=True,
            )
        )

    # 4. Extract clearly structured or form-prefixed medicine lines + separate-line regimens/durations
    if medicines:
        lines = [ln for ln in lines if not table_row_re.match(ln)]
    skip_headers = (
        "patient",
        "address",
        "phone",
        "diagnosis",
        "signature",
        "dr.",
        "date:",
        "exp date",
        "edition of",
        "webwww",
        "email",
        "total amount",
        "medical facility",
    )

    def _is_medicine_start(line_text: str, next_line: str | None = None) -> tuple[str | None, str | None, str]:
        lower = line_text.lower()
        if any(h in lower for h in skip_headers) and not lower.startswith("rx"):
            return None, None, ""
        if _PRICE_OR_NOISE_LINE_RE.match(line_text):
            return None, None, ""
        if (
            _SIGNA_INLINE_RE.match(line_text)
            or _SIGNA_START_RE.match(line_text)
            or _FOOD_RE.match(line_text)
            or _DURATION_RE.match(line_text)
            or _FREQ_RE.match(line_text)
            or _REGIMEN_RE.match(line_text)
            or _DOSE_ADMIN_RE.match(line_text)
        ):
            return None, None, ""

        rx_m = _RX_LINE_RE.match(line_text)
        if rx_m:
            raw_nm = rx_m.group(1).strip(" :-.,;!'\"")
            st_val = rx_m.group(2).strip()
            rst = rx_m.group(3).strip()
            if len(raw_nm) >= 3 and any(ch.isalpha() for ch in raw_nm):
                return raw_nm, st_val, rst

        pref_m = _MED_FORM_PREFIX_RE.match(line_text)
        if pref_m:
            body = pref_m.group(1).strip(" :-.,;!'\"")
            st_m = _STRENGTH_RE.search(body)
            st_val = st_m.group(1).strip() if st_m else None
            dose_m = _DOSE_ADMIN_RE.search(body) if st_m is None else None
            split_idx = st_m.start() if st_m else (dose_m.start() if dose_m else None)
            raw_nm = body[:split_idx].strip(" :-.,;!'\"") if split_idx is not None else body
            rst = body[split_idx:].strip() if (split_idx is not None and st_m is None) else (body[st_m.end():].strip() if st_m else "")
            if len(raw_nm) >= 3 and sum(1 for c in raw_nm if c.isalpha()) >= 2:
                return raw_nm, st_val, rst

        # Separate-line unprefixed medicine name paired directly with next line's strength or regimen
        if (
            next_line is not None
            and not _DATE_NUMERIC_RE.match(line_text)
            and not _DATE_TEXT_RE.match(line_text)
            and re.match(r"^[A-Za-z][A-Za-z0-9\-\s]{2,40}$", line_text)
            and sum(1 for c in line_text if c.isalpha()) >= 3
            and (
                _STANDALONE_STRENGTH_RE.match(next_line)
                or _REGIMEN_RE.match(next_line)
                or _DOSE_ADMIN_RE.match(next_line)
            )
        ):
            return line_text.strip(" :-.,;!'\"") , None, ""

        return None, None, ""

    def _normalize_regimen_token(token: str) -> tuple[str, bool]:
        compact = re.sub(r"\s+", "", token)
        normalized = compact.replace("O", "0").replace("o", "0").replace("I", "1").replace("l", "1").replace("|", "1")
        was_ambiguous = normalized != compact
        return normalized, was_ambiguous

    idx = 0
    while idx < len(lines):
        line = lines[idx]
        nxt_peek = lines[idx + 1] if (idx + 1) < len(lines) else None
        raw_name, strength_val, rest = _is_medicine_start(line, nxt_peek)
        if not raw_name:
            idx += 1
            continue

        med_form = _detect_medicine_form(line)
        follow_lines: list[str] = [rest] if rest and re.search(r"[A-Za-z0-9]", rest) else []
        source_snippets: list[str] = [line]
        lookahead = idx + 1
        skipped_noise = 0
        while lookahead < len(lines) and lookahead <= idx + 7:
            nxt = lines[lookahead]
            nxt_lower = nxt.lower()
            peek_after = lines[lookahead + 1] if (lookahead + 1) < len(lines) else None
            if _is_medicine_start(nxt, peek_after)[0] is not None:
                break
            if any(h in nxt_lower for h in skip_headers) or _SIGNATURE_LABEL_RE.search(nxt) or _PRICE_OR_NOISE_LINE_RE.match(nxt):
                break
            # Stop absorbing if we hit an unrelated date header
            if _DATE_NUMERIC_RE.match(nxt) or _DATE_TEXT_RE.match(nxt):
                break
            if _STANDALONE_STRENGTH_RE.match(nxt) and strength_val is None:
                strength_val = _STANDALONE_STRENGTH_RE.match(nxt).group(1).strip()
                source_snippets.append(nxt)
                lookahead += 1
                continue
            if (
                _REGIMEN_RE.search(nxt)
                or _FREQ_RE.search(nxt)
                or _FOOD_RE.search(nxt)
                or _DURATION_RE.search(nxt)
                or _DOSE_ADMIN_RE.search(nxt)
                or _ROUTE_RE.search(nxt)
                or nxt_lower == "massage"
                or any(k in nxt_lower for k in ("massage", "before meal", "after meal", "after food", "before food", "with food", "empty stomach", "half hour", "half an hour", "minutes after", "minutes before"))
            ):
                follow_lines.append(nxt)
                source_snippets.append(nxt)
                lookahead += 1
                continue
            # Preserve ambiguous dash-like numeric dosing fragments without inventing frequency
            if re.match(r"^\s*\d+\s*[-]\s*\d+(?:\s*\.?\s*)$", nxt):
                follow_lines.append(nxt)
                source_snippets.append(nxt)
                lookahead += 1
                continue
            if skipped_noise < 3 and len(nxt) <= 20:
                skipped_noise += 1
                lookahead += 1
                continue
            break

        combined_follow = " ".join(part for part in follow_lines if part).strip()
        joined_source = " | ".join(source_snippets)

        generic_match = _GENERIC_RE.search(line)
        reg_match = _REGIMEN_RE.search(combined_follow) or _REGIMEN_RE.search(line)
        freq_match = _FREQ_RE.search(combined_follow) or _FREQ_RE.search(line) or (_FREQ_RE.search(combined_signa) if combined_signa else None)
        food_match = _FOOD_RE.search(combined_follow) or _FOOD_RE.search(line) or (_FOOD_RE.search(combined_signa) if combined_signa else None)
        dose_match = _DOSE_ADMIN_RE.search(combined_follow) or _DOSE_ADMIN_RE.search(line) or (_DOSE_ADMIN_RE.search(combined_signa) if combined_signa else None)

        freq_pattern_val: str | None = None
        freq_pattern_src: str | None = None
        freq_val: str | None = None
        freq_src: str | None = None
        m_dose_val: str | None = None
        a_dose_val: str | None = None
        e_dose_val: str | None = None
        freq_ambiguous = False

        if reg_match:
            norm_pat, freq_ambiguous = _normalize_regimen_token(reg_match.group(1))
            freq_pattern_val = norm_pat
            freq_pattern_src = reg_match.group(0)
            human_freq, m_dose_val, a_dose_val, e_dose_val = _interpret_frequency_pattern(norm_pat)
            freq_val = human_freq
            freq_src = reg_match.group(0)
        if freq_match:
            freq_val = _interpret_textual_frequency(freq_match.group(1))
            freq_src = freq_match.group(0)

        dur_match = _DURATION_RE.search(combined_follow) or _DURATION_RE.search(line) or (_DURATION_RE.search(combined_signa) if combined_signa else None)
        dur_val: str | None = None
        dur_src: str | None = None
        dur_days: int | None = None
        if dur_match:
            dur_src = dur_match.group(0)
            dur_val, dur_days = _normalize_duration_value(dur_match.group(1))

        route_match = _ROUTE_RE.search(combined_follow) or _ROUTE_RE.search(line) or (_ROUTE_RE.search(combined_signa) if combined_signa else None)
        food_val = food_match.group(1) if food_match else None
        food_src = food_match.group(0) if food_match else None
        dose_val = dose_match.group(1).strip() if dose_match else None
        dose_src = dose_match.group(0) if dose_match else None

        # Derive start/end date ONLY when unambiguous start date AND clear duration exist
        calc_start_val: str | None = None
        calc_end_val: str | None = None
        if date_field.value and dur_days is not None and dur_days >= 1:
            try:
                parsed_start = date.fromisoformat(date_field.value)
                calc_start_val = parsed_start.isoformat()
                calc_end_val = (parsed_start + timedelta(days=dur_days - 1)).isoformat()
            except ValueError:
                pass

        add_note = "Massage" if "massage" in combined_follow.lower() else None
        inst_val = combined_follow or combined_signa
        inst_src = joined_source if combined_follow else combined_signa

        item = ExtractedMedicineItem(
            medicine_name=_field(
                raw_name,
                source_text=line,
                confidence=min(base_conf, 0.75),
                force_needs_review=True if from_uncalibrated_ocr or strength_val is None else False,
            ),
            generic_name=_field(
                generic_match.group(1) if generic_match else None,
                source_text=line if generic_match else None,
                confidence=min(base_conf, 0.65) if generic_match else None,
                force_needs_review=from_uncalibrated_ocr,
            ),
            medicine_form=_field(
                med_form,
                source_text=line if med_form else None,
                confidence=min(base_conf, 0.8) if med_form else None,
                force_needs_review=from_uncalibrated_ocr,
            ),
            strength=_field(
                strength_val,
                source_text=joined_source if strength_val else None,
                confidence=min(base_conf, 0.85) if strength_val else None,
                force_needs_review=from_uncalibrated_ocr,
            ),
            dose_per_administration=_field(
                dose_val,
                source_text=dose_src,
                confidence=min(base_conf, 0.8) if dose_val else None,
                force_needs_review=from_uncalibrated_ocr,
            ),
            dosage_instructions=_field(
                inst_val,
                source_text=inst_src,
                confidence=min(base_conf, 0.6) if inst_val else None,
                force_needs_review=True if from_uncalibrated_ocr else False,
            ),
            food_instructions=_field(
                food_val,
                source_text=food_src,
                confidence=min(base_conf, 0.75) if food_val else None,
                force_needs_review=from_uncalibrated_ocr,
            ),
            additional_instructions=_field(
                add_note,
                source_text=joined_source if add_note else None,
                confidence=min(base_conf, 0.7) if add_note else None,
                force_needs_review=from_uncalibrated_ocr,
            ),
            frequency_pattern=_field(
                freq_pattern_val,
                source_text=freq_pattern_src,
                confidence=min(base_conf, 0.75) if freq_pattern_val else None,
                force_needs_review=True if from_uncalibrated_ocr or freq_ambiguous else False,
            ),
            frequency=_field(
                freq_val,
                source_text=freq_src,
                confidence=min(base_conf, 0.75) if freq_val else None,
                force_needs_review=True if from_uncalibrated_ocr or reg_match or freq_ambiguous else False,
            ),
            morning_dose=_field(
                m_dose_val,
                source_text=freq_pattern_src if m_dose_val is not None else None,
                confidence=min(base_conf, 0.75) if m_dose_val is not None else None,
                force_needs_review=True if from_uncalibrated_ocr or freq_ambiguous else False,
            ),
            afternoon_dose=_field(
                a_dose_val,
                source_text=freq_pattern_src if a_dose_val is not None else None,
                confidence=min(base_conf, 0.75) if a_dose_val is not None else None,
                force_needs_review=True if from_uncalibrated_ocr or freq_ambiguous else False,
            ),
            evening_dose=_field(
                e_dose_val,
                source_text=freq_pattern_src if e_dose_val is not None else None,
                confidence=min(base_conf, 0.75) if e_dose_val is not None else None,
                force_needs_review=True if from_uncalibrated_ocr or freq_ambiguous else False,
            ),
            duration=_field(
                dur_val,
                source_text=dur_src,
                confidence=min(base_conf, 0.8) if dur_val else None,
                force_needs_review=from_uncalibrated_ocr,
            ),
            duration_value=_field(
                dur_val.split(" ", 1)[0] if dur_val and " " in dur_val else None,
                source_text=dur_src,
                confidence=min(base_conf, 0.8) if dur_val else None,
                force_needs_review=from_uncalibrated_ocr,
            ),
            duration_unit=_field(
                dur_val.split(" ", 1)[1] if dur_val and " " in dur_val else None,
                source_text=dur_src,
                confidence=min(base_conf, 0.8) if dur_val else None,
                force_needs_review=from_uncalibrated_ocr,
            ),
            start_date=_field(
                calc_start_val,
                source_text=date_field.source_text if calc_start_val else None,
                confidence=min(base_conf, 0.8) if calc_start_val else None,
                force_needs_review=from_uncalibrated_ocr,
            ),
            end_date=_field(
                calc_end_val,
                source_text=f"{calc_start_val} + {dur_val}" if calc_end_val else None,
                confidence=min(base_conf, 0.8) if calc_end_val else None,
                force_needs_review=from_uncalibrated_ocr,
            ),
            route_of_administration=_field(
                route_match.group(1) if route_match else None,
                source_text=route_match.group(0) if route_match else None,
                confidence=min(base_conf, 0.75) if route_match else None,
                force_needs_review=from_uncalibrated_ocr,
            ),
            raw_prescription_text=joined_source,
            needs_review=True,
        )
        medicines.append(item)
        idx = lookahead

    # 5. Fallback for handwritten / form-based prescriptions with an (Inscription) block
    if not medicines:
        in_inscription = False
        inscription_lines: list[str] = []
        for line in lines:
            if _INSCRIPTION_START_RE.match(line):
                in_inscription = True
                continue
            if in_inscription:
                if _INSCRIPTION_END_RE.match(line):
                    break
                if len(line) >= 3 and any(ch.isalpha() for ch in line):
                    inscription_lines.append(line)

        if inscription_lines:
            sig_freq = _FREQ_RE.search(combined_signa) if combined_signa else None
            sig_dur = _DURATION_RE.search(combined_signa) if combined_signa else None
            sig_route = _ROUTE_RE.search(combined_signa) if combined_signa else None

            for raw_entry in inscription_lines:
                cleaned_entry = re.sub(r"[^A-Za-z0-9\s./\-()]", "", raw_entry).strip()
                if len(cleaned_entry) < 3 or sum(1 for ch in cleaned_entry if ch.isalpha()) < 4:
                    continue
                strength_match = _STRENGTH_RE.search(raw_entry)
                sig_dose = _DOSE_ADMIN_RE.search(combined_signa) if combined_signa else None
                medicines.append(
                    ExtractedMedicineItem(
                        medicine_name=ExtractedField(
                            value=cleaned_entry,
                            source_text=raw_entry,
                            confidence=min(base_conf, 0.4),
                            review_status=FieldReviewStatus.NEEDS_REVIEW,
                        ),
                        strength=_field(
                            strength_match.group(1) if strength_match else None,
                            source_text=raw_entry if strength_match else None,
                            confidence=min(base_conf, 0.5) if strength_match else None,
                            force_needs_review=True,
                        ),
                        dose_per_administration=_field(
                            sig_dose.group(1).strip() if sig_dose else None,
                            source_text=combined_signa if sig_dose else None,
                            confidence=min(base_conf, 0.5) if sig_dose else None,
                            force_needs_review=True,
                        ),
                        dosage_instructions=ExtractedField(
                            value=combined_signa,
                            source_text=combined_signa,
                            confidence=min(base_conf, 0.45) if combined_signa else None,
                            review_status=FieldReviewStatus.NEEDS_REVIEW,
                        ),
                        frequency=ExtractedField(
                            value=_interpret_textual_frequency(sig_freq.group(1)) if sig_freq else None,
                            source_text=combined_signa if sig_freq else None,
                            confidence=min(base_conf, 0.5) if sig_freq else None,
                            review_status=FieldReviewStatus.NEEDS_REVIEW,
                        ),
                        duration=ExtractedField(
                            value=_normalize_duration_value(sig_dur.group(1))[0] if sig_dur else None,
                            source_text=combined_signa if sig_dur else None,
                            confidence=min(base_conf, 0.5) if sig_dur else None,
                            review_status=FieldReviewStatus.NEEDS_REVIEW,
                        ),
                        route_of_administration=ExtractedField(
                            value=sig_route.group(1) if sig_route else None,
                            source_text=combined_signa if sig_route else None,
                            confidence=min(base_conf, 0.5) if sig_route else None,
                            review_status=FieldReviewStatus.NEEDS_REVIEW,
                        ),
                    )
                )
            warnings.append(
                "Handwritten/form prescription lines were auto-detected as unverified drafts. "
                "Verify every medicine name and dosage against the original image."
            )

    if from_uncalibrated_ocr:
        warnings.append(
            "OCR model scores are uncalibrated heuristics. Compare every extracted field against the original document before confirming."
        )

    if not medicines:
        warnings.append(
            "No medicine lines could be confidently parsed; manual review is required."
        )
    else:
        for idx, med in enumerate(medicines, start=1):
            if (
                med.dosage_instructions.value is None
                or med.frequency.value is None
                or med.duration.value is None
            ):
                warnings.append(
                    f"Medicine entry #{idx} has missing dosage/frequency/duration fields requiring manual review."
                )

    return PrescriptionExtraction(
        prescription_date=date_field,
        prescribing_doctor=doctor_field,
        medicines=medicines,
        requires_manual_review=True,
        warnings=warnings,
    )


_LAST_STRUCTURING_MODEL: str | None = None


def _clean_optional_str(value: Any) -> str | None:
    """Return stripped string if value is a non-empty string/int/float (not bool), else None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned if cleaned else None
    return None


async def _call_groq_structuring(redacted_ocr_text: str) -> dict[str, Any]:
    """Call Groq Cloud text model to organize PII-redacted OCR text into strict JSON.

    NOTE: Groq receives ONLY plain OCR text. It never receives or views the
    original prescription image.
    """
    global _LAST_STRUCTURING_MODEL
    from groq import AsyncGroq, BadRequestError, NotFoundError

    client = AsyncGroq(
        api_key=settings.resolved_groq_api_key,
        timeout=settings.GROQ_TIMEOUT_SECONDS,
    )
    system_prompt = (
        "You organize already-recognized plain OCR text from a prescription into structured JSON drafts.\n"
        "IMPORTANT: You ONLY receive plain OCR text. You have NOT seen the original prescription image.\n"
        "NEVER claim to have viewed or understood the image.\n"
        "STRICT SAFETY RULES:\n"
        "1. Return valid JSON ONLY matching:\n"
        '{"prescription_date": str|null, "prescribing_doctor": str|null, '
        '"general_instructions": str|null, "follow_up_instructions": str|null, '
        '"medicines": [{"name": str|null, "generic_name": str|null, "medicine_form": str|null, '
        '"strength": str|null, "dose_per_administration": str|null, '
        '"morning_dose": str|null, "afternoon_dose": str|null, "evening_dose": str|null, '
        '"bedtime_dose": str|null, "frequency_pattern": str|null, "frequency": str|null, '
        '"duration": str|null, "duration_value": str|null, "duration_unit": str|null, '
        '"food_instructions": str|null, "additional_instructions": str|null, '
        '"dosage_instructions": str|null, "route_of_administration": str|null, '
        '"source_text": str|null}]}.\n'
        "2. NEVER invent, guess, complete, or silently autocorrect unclear medicine names, strengths, "
        "doses, frequencies, or durations.\n"
        "3. NEVER infer missing fields from other medicines.\n"
        "4. If a field is ambiguous, unreadable, or absent in the OCR text, set it to null.\n"
        "5. Include the exact OCR line snippet in `source_text`."
    )

    configured_model = settings.GROQ_MODEL.strip() or "llama-3.3-70b-versatile"

    from app.services.langfuse_service import (
        classify_error_category,
        extract_token_usage,
        trace_llm_generation,
    )

    with trace_llm_generation(
        operation="prescription_structuring",
        provider="groq",
        model=configured_model,
        fallback=False,
    ) as obs_state:
        async def _complete(model_name: str) -> str:
            completion = await client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"OCR Text (PII redacted; no image provided):\n{redacted_ocr_text}"},
                ],
                temperature=0.0,
                max_tokens=1200,
                response_format={"type": "json_object"},
            )
            obs_state.usage_details = extract_token_usage(completion)
            return completion.choices[0].message.content or ""

        try:
            try:
                raw_content = await _complete(configured_model)
                _LAST_STRUCTURING_MODEL = configured_model
                obs_state.model = configured_model
            except (NotFoundError, BadRequestError) as exc:
                err_low = str(exc).lower()
                if any(tok in err_low for tok in ("decommissioned", "model_not_found", "does not exist", "not found")):
                    from app.services.assistant_service import _pick_fallback_groq_model

                    fallback_model = await _pick_fallback_groq_model(client, configured_model)
                    if not fallback_model:
                        raise
                    raw_content = await _complete(fallback_model)
                    _LAST_STRUCTURING_MODEL = fallback_model
                    obs_state.model = fallback_model
                else:
                    raise

            parsed = json.loads(raw_content)
            if not isinstance(parsed, dict):
                raise ValueError("Groq structuring output must be a JSON object.")
            obs_state.outcome = "success"
            return parsed
        except Exception as exc:
            obs_state.outcome = "error"
            obs_state.error_category = classify_error_category(exc)
            raise


def _classify_groq_structuring_error(exc: Exception) -> str:
    """Map Groq/network/parsing errors to a safe, sanitized structuring status code."""
    exc_name = type(exc).__name__.lower()
    if isinstance(exc, TimeoutError) or "timeout" in exc_name:
        return "timeout"
    if isinstance(exc, PermissionError) or any(tok in exc_name for tok in ("authentication", "permission")):
        return "invalid_api_key"
    if isinstance(exc, (json.JSONDecodeError, ValueError, TypeError)):
        return "malformed_output"
    return "api_error"


async def structure_prescription_with_optional_groq(
    full_text: str,
    overall_confidence: float | None = None,
    from_uncalibrated_ocr: bool = False,
) -> PrescriptionExtraction:
    """Structure OCR text with deterministic regex fallback (and opt-in PII-redacted Groq).

    Groq ONLY structures the plain OCR text supplied to it. It never performs image OCR.
    On missing key, timeout, API failure, or malformed output, the deterministic local
    TrOCR/PyMuPDF parser result is returned unchanged with an explicit status & warning.
    """
    global _LAST_STRUCTURING_MODEL
    fallback = parse_prescription_text(
        full_text,
        overall_confidence=overall_confidence,
        from_uncalibrated_ocr=from_uncalibrated_ocr,
    )
    fallback.structuring_method = "local_parser"
    fallback.structuring_model = None

    if not settings.OCR_GROQ_STRUCTURING_ENABLED:
        fallback.structuring_status = "disabled"
        return fallback

    if not full_text.strip():
        fallback.structuring_status = "empty_ocr_text"
        return fallback

    if not settings.resolved_groq_api_key:
        fallback.structuring_status = "missing_api_key"
        fallback.warnings.append(
            "Groq text structuring is enabled but GROQ_API_KEY is not configured; "
            "keeping local OCR extraction draft."
        )
        return fallback

    _LAST_STRUCTURING_MODEL = None
    redacted_text = redact_pii_for_llm(full_text)
    try:
        data = await _call_groq_structuring(redacted_text)
        if not isinstance(data, dict):
            raise ValueError("Expected JSON object from Groq structuring.")
        raw_meds = data.get("medicines")
        if not isinstance(raw_meds, list):
            raise ValueError("Expected 'medicines' list from Groq structuring.")

        meds: list[ExtractedMedicineItem] = []
        for entry in raw_meds:
            if not isinstance(entry, dict):
                continue
            med_name = _clean_optional_str(entry.get("name"))
            src = _clean_optional_str(entry.get("source_text"))
            if not med_name and not src:
                continue
            dur_val_raw = _clean_optional_str(entry.get("duration_value"))
            dur_unit_raw = _clean_optional_str(entry.get("duration_unit"))
            dur_raw = _clean_optional_str(entry.get("duration"))
            if not dur_raw and dur_val_raw and dur_unit_raw:
                dur_raw = f"{dur_val_raw} {dur_unit_raw}"
            meds.append(
                ExtractedMedicineItem(
                    medicine_name=_field(med_name, source_text=src, confidence=overall_confidence, force_needs_review=True),
                    generic_name=_field(_clean_optional_str(entry.get("generic_name")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    medicine_form=_field(_clean_optional_str(entry.get("medicine_form")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    strength=_field(_clean_optional_str(entry.get("strength")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    dose_per_administration=_field(_clean_optional_str(entry.get("dose_per_administration")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    dosage_instructions=_field(_clean_optional_str(entry.get("dosage_instructions")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    food_instructions=_field(_clean_optional_str(entry.get("food_instructions")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    additional_instructions=_field(_clean_optional_str(entry.get("additional_instructions")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    frequency_pattern=_field(_clean_optional_str(entry.get("frequency_pattern")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    frequency=_field(_clean_optional_str(entry.get("frequency")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    morning_dose=_field(_clean_optional_str(entry.get("morning_dose")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    afternoon_dose=_field(_clean_optional_str(entry.get("afternoon_dose")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    evening_dose=_field(_clean_optional_str(entry.get("evening_dose")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    bedtime_dose=_field(_clean_optional_str(entry.get("bedtime_dose")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    duration=_field(dur_raw, source_text=src, confidence=overall_confidence, force_needs_review=True),
                    duration_value=_field(dur_val_raw, source_text=src, confidence=overall_confidence, force_needs_review=True),
                    duration_unit=_field(dur_unit_raw, source_text=src, confidence=overall_confidence, force_needs_review=True),
                    route_of_administration=_field(_clean_optional_str(entry.get("route_of_administration")), source_text=src, confidence=overall_confidence, force_needs_review=True),
                    raw_prescription_text=src,
                    needs_review=True,
                )
            )

        if not meds:
            raise ValueError("Groq structuring returned no usable medicine entries.")

        raw_date = _clean_optional_str(data.get("prescription_date"))
        iso_date = _normalize_date_to_iso(raw_date) if raw_date else None
        doc_name = _clean_optional_str(data.get("prescribing_doctor"))
        gen_inst = _clean_optional_str(data.get("general_instructions"))
        follow_up = _clean_optional_str(data.get("follow_up_instructions"))

        warnings = [
            "Structured from PII-redacted OCR text via Groq text model "
            "(Groq did NOT view the prescription image). Verify every field against the original document."
        ]
        if from_uncalibrated_ocr:
            warnings.append(
                "OCR model scores are uncalibrated heuristics. Compare every extracted field against the original document before confirming."
            )

        return PrescriptionExtraction(
            prescription_date=_field(iso_date or raw_date, source_text=raw_date, confidence=overall_confidence, force_needs_review=True),
            prescribing_doctor=_field(doc_name, source_text=doc_name, confidence=overall_confidence, force_needs_review=True),
            general_instructions=_field(gen_inst, source_text=gen_inst, confidence=overall_confidence, force_needs_review=True),
            follow_up_instructions=_field(follow_up, source_text=follow_up, confidence=overall_confidence, force_needs_review=True),
            medicines=meds,
            requires_manual_review=True,
            warnings=warnings,
            structuring_method="groq_text_structuring",
            structuring_model=_LAST_STRUCTURING_MODEL or settings.GROQ_MODEL,
            structuring_status="succeeded",
        )
    except Exception as exc:
        err_status = _classify_groq_structuring_error(exc)
        logger.warning(
            "Optional Groq OCR structuring failed (%s: %s); using deterministic local parser.",
            err_status,
            type(exc).__name__,
        )
        fallback.structuring_method = "groq_fallback_to_local"
        fallback.structuring_model = _LAST_STRUCTURING_MODEL or settings.GROQ_MODEL
        fallback.structuring_status = err_status
        fallback.warnings.append(
            f"Groq text structuring was unavailable ({err_status}); "
            "keeping local OCR extraction draft for manual review."
        )
        return fallback
