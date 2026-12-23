"""OCR processing and conservative structured prescription extraction.

Uses PyMuPDF (`fitz`) for multi-page PDF text extraction and rasterization of
scanned pages, Pillow for image preprocessing, and Tesseract OCR (`pytesseract`)
for optical character recognition.

Medical safety rules:
- Never fabricate text when OCR fails or Tesseract is unavailable.
- Never guess unclear medicine names or infer missing dosage/frequency.
- Flag unclear or missing fields as `needs_review`.
"""

import io
import re
from pathlib import Path

import pymupdf
import pytesseract
from PIL import Image, ImageFilter, ImageOps
from pytesseract import Output, TesseractNotFoundError

from app.config import settings
from app.schemas.prescription import (
    ExtractedField,
    ExtractedMedicineItem,
    FieldReviewStatus,
    OCRPageResult,
    PrescriptionExtraction,
)

# Conservative regexes that match only clearly written prescription patterns.
_DATE_RE = re.compile(
    r"(?:date\s*[:\-]?\s*)?(\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}\b)",
    re.IGNORECASE,
)
_DOCTOR_RE = re.compile(
    r"\b(Dr\.?\s+[A-Z][A-Za-z.\s]{1,50}?)(?=\s*(?:\n|$|,|;|\||Reg|MBBS|MD|Date))",
)
_RX_LINE_RE = re.compile(
    r"^\s*(?:Rx[:.\s]+|\d+[.)]\s+|[-*]\s+)?([A-Za-z][A-Za-z0-9\s\-]{1,40}?)\s+(\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|mL|IU|units?))(.*)$",
    re.IGNORECASE,
)
_STRENGTH_RE = re.compile(r"\b(\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|mL|IU|units?))\b", re.IGNORECASE)
_FREQ_RE = re.compile(
    r"\b(once daily|twice daily|thrice daily|three times daily|four times daily|"
    r"every\s+\d+\s+hours?|at bedtime|as needed|OD|BD|BID|TDS|TID|QID|PRN|HS)\b",
    re.IGNORECASE,
)
_DURATION_RE = re.compile(
    r"\b((?:for\s+)?\d+\s*(?:day|days|week|weeks|month|months))\b",
    re.IGNORECASE,
)
_ROUTE_RE = re.compile(
    r"\b(oral(?:ly)?|PO|IV|intravenous|IM|intramuscular|topical(?:ly)?|"
    r"subcutaneous|SC|inhal(?:ed|ation)|ophthalmic|otic|nasal|sublingual)\b",
    re.IGNORECASE,
)
_GENERIC_RE = re.compile(r"\(([^)]{2,60})\)")

_MIN_NATIVE_PDF_CHARS = 20


def _configure_tesseract() -> None:
    if settings.TESSERACT_CMD and settings.TESSERACT_CMD.strip():
        pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_CMD.strip()


def preprocess_image(image: Image.Image) -> Image.Image:
    """Apply lightweight preprocessing to improve OCR legibility."""
    grayscale = ImageOps.grayscale(image)
    if grayscale.width < 1200:
        scale = 1200 / max(grayscale.width, 1)
        new_size = (int(grayscale.width * scale), int(grayscale.height * scale))
        grayscale = grayscale.resize(new_size, Image.Resampling.LANCZOS)
    contrasted = ImageOps.autocontrast(grayscale)
    return contrasted.filter(ImageFilter.SHARPEN)


def run_tesseract_on_image(
    image: Image.Image,
) -> tuple[str, float | None, str | None]:
    """Run Tesseract OCR on a Pillow image.

    Returns (text, mean_confidence_0_to_1, error_note).
    """
    _configure_tesseract()
    processed = preprocess_image(image)

    try:
        data = pytesseract.image_to_data(processed, output_type=Output.DICT)
    except TesseractNotFoundError:
        return (
            "",
            None,
            "Tesseract OCR engine is not installed or not configured on PATH.",
        )
    except pytesseract.TesseractError:
        return "", None, "Tesseract failed to read text from this image."

    words: list[str] = []
    confidences: list[float] = []
    for raw_text, raw_conf in zip(data.get("text", []), data.get("conf", [])):
        word = str(raw_text).strip()
        if not word:
            continue
        words.append(word)
        try:
            conf_val = float(raw_conf)
            if conf_val >= 0:
                confidences.append(conf_val / 100.0)
        except (TypeError, ValueError):
            pass

    full_text = pytesseract.image_to_string(processed).strip()
    mean_conf = (
        round(sum(confidences) / len(confidences), 3) if confidences else None
    )

    if not full_text:
        return "", mean_conf, "No readable text detected by OCR."

    return full_text, mean_conf, None


def extract_text_from_document(
    file_path: Path,
    mime_type: str,
) -> tuple[list[OCRPageResult], str, str | None]:
    """Extract text page-by-page from an image or multi-page PDF.

    Returns (pages, combined_text, fatal_error_message).
    """
    if not file_path.is_file():
        return [], "", "Stored prescription document could not be located."

    pages: list[OCRPageResult] = []

    if mime_type == "application/pdf":
        try:
            with pymupdf.open(file_path) as pdf_doc:
                if pdf_doc.page_count == 0:
                    return [], "", "PDF document contains no readable pages."

                for index in range(pdf_doc.page_count):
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
                            )
                        )
                        continue

                    # Scanned PDF page: render to image and run Tesseract OCR
                    pix = page.get_pixmap(dpi=200)
                    img_bytes = pix.tobytes("png")
                    with Image.open(io.BytesIO(img_bytes)) as page_img:
                        ocr_text, ocr_conf, note = run_tesseract_on_image(page_img)

                    method = "tesseract_ocr" if ocr_text else "failed"
                    pages.append(
                        OCRPageResult(
                            page_number=page_num,
                            text=ocr_text,
                            method=method,
                            confidence=ocr_conf,
                            note=note,
                        )
                    )
        except Exception:
            return [], "", "Unable to process PDF document."
    else:
        try:
            with Image.open(file_path) as img:
                ocr_text, ocr_conf, note = run_tesseract_on_image(img)
        except Exception:
            return [], "", "Unable to open or preprocess image document."

        pages.append(
            OCRPageResult(
                page_number=1,
                text=ocr_text,
                method="tesseract_ocr" if ocr_text else "failed",
                confidence=ocr_conf,
                note=note,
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


def _field(
    value: str | None,
    source_text: str | None = None,
    confidence: float | None = None,
) -> ExtractedField:
    if value is None or not value.strip():
        return ExtractedField(
            value=None,
            source_text=source_text,
            confidence=None,
            review_status=FieldReviewStatus.NEEDS_REVIEW,
        )
    status = (
        FieldReviewStatus.EXTRACTED
        if (confidence is not None and confidence >= 0.7)
        else FieldReviewStatus.NEEDS_REVIEW
    )
    return ExtractedField(
        value=value.strip(),
        source_text=source_text.strip() if source_text else None,
        confidence=confidence,
        review_status=status,
    )


def parse_prescription_text(
    full_text: str,
    overall_confidence: float | None = None,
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

    # Extract prescription date if clearly present
    date_field = _field(None)
    date_match = _DATE_RE.search(full_text)
    if date_match:
        date_field = _field(
            value=date_match.group(1),
            source_text=date_match.group(0),
            confidence=min(base_conf, 0.85),
        )

    # Extract prescribing doctor if clearly labeled with "Dr."
    doctor_field = _field(None)
    doctor_match = _DOCTOR_RE.search(full_text)
    if doctor_match:
        doctor_field = _field(
            value=doctor_match.group(1).strip(),
            source_text=doctor_match.group(0).strip(),
            confidence=min(base_conf, 0.8),
        )

    # Extract candidate medicine lines that clearly include a name + strength
    medicines: list[ExtractedMedicineItem] = []
    for raw_line in full_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("--- Page "):
            continue
        lower = line.lower()
        if any(
            header in lower
            for header in ("patient", "address", "phone", "diagnosis", "signature", "dr.", "date:")
        ):
            if not lower.startswith("rx"):
                continue

        match = _RX_LINE_RE.match(line)
        if not match:
            continue

        raw_name = match.group(1).strip(" :-.")
        strength_val = match.group(2).strip()
        rest = match.group(3).strip()

        # Skip lines whose name looks too short or noisy
        if len(raw_name) < 3:
            continue

        generic_match = _GENERIC_RE.search(line)
        freq_match = _FREQ_RE.search(rest) or _FREQ_RE.search(line)
        dur_match = _DURATION_RE.search(rest) or _DURATION_RE.search(line)
        route_match = _ROUTE_RE.search(rest) or _ROUTE_RE.search(line)

        item = ExtractedMedicineItem(
            medicine_name=_field(raw_name, source_text=line, confidence=min(base_conf, 0.75)),
            generic_name=_field(
                generic_match.group(1) if generic_match else None,
                source_text=line if generic_match else None,
                confidence=min(base_conf, 0.65) if generic_match else None,
            ),
            strength=_field(strength_val, source_text=line, confidence=min(base_conf, 0.85)),
            dosage_instructions=_field(
                rest if rest else None,
                source_text=line if rest else None,
                confidence=min(base_conf, 0.6) if rest else None,
            ),
            frequency=_field(
                freq_match.group(1) if freq_match else None,
                source_text=line if freq_match else None,
                confidence=min(base_conf, 0.8) if freq_match else None,
            ),
            duration=_field(
                dur_match.group(1) if dur_match else None,
                source_text=line if dur_match else None,
                confidence=min(base_conf, 0.8) if dur_match else None,
            ),
            route_of_administration=_field(
                route_match.group(1) if route_match else None,
                source_text=line if route_match else None,
                confidence=min(base_conf, 0.75) if route_match else None,
            ),
        )
        medicines.append(item)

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
