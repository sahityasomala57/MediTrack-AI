"""Secure file validation and private upload storage helpers."""

import io
import re
from pathlib import Path
from uuid import uuid4

import pymupdf
from fastapi import HTTPException, UploadFile, status
from PIL import Image, UnidentifiedImageError

from app.config import settings

ALLOWED_EXTENSIONS: dict[str, str] = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}

ALLOWED_MIME_TYPES: set[str] = {
    "application/pdf",
    "image/jpeg",
    "image/png",
}

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]")


def sanitize_display_filename(filename: str | None) -> str:
    """Return a safe display-only filename stripped of paths and unsafe chars."""
    if not filename:
        return "document"
    base_name = Path(filename.replace("\\", "/")).name
    cleaned = _SAFE_NAME_RE.sub("_", base_name).strip("._")
    return cleaned[:150] or "document"


def get_upload_root() -> Path:
    """Return the resolved private upload directory, creating it if needed."""
    root = Path(settings.UPLOAD_DIR).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def resolve_stored_file(storage_filename: str) -> Path:
    """Resolve a stored server-side filename and guard against path traversal."""
    root = get_upload_root()
    candidate = (root / storage_filename).resolve()
    if not candidate.is_relative_to(root) or candidate == root:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid document storage reference.",
        )
    return candidate


def _detect_magic_mime(content: bytes) -> str | None:
    """Inspect magic bytes to determine the real file type."""
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    if content.startswith(b"\xFF\xD8\xFF"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


def _validate_actual_content(content: bytes, expected_mime: str) -> None:
    """Verify the uploaded bytes parse cleanly as the declared document type."""
    if expected_mime == "application/pdf":
        try:
            with pymupdf.open(stream=content, filetype="pdf") as pdf_doc:
                if pdf_doc.page_count < 1:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Uploaded PDF contains no pages.",
                    )
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded PDF file is corrupted or unreadable.",
            ) from exc
        return

    try:
        with Image.open(io.BytesIO(content)) as img:
            img.verify()
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image file is corrupted or unreadable.",
        ) from exc


async def validate_and_save_prescription_upload(
    upload: UploadFile,
) -> tuple[str, str, str, int]:
    """Validate an uploaded prescription and save it under a server-generated name.

    Returns (original_display_name, storage_filename, verified_mime_type, size_bytes).
    """
    display_name = sanitize_display_filename(upload.filename)
    ext = Path(display_name).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported file extension. Allowed types: PDF, JPG, JPEG, PNG.",
        )

    declared_mime = (upload.content_type or "").split(";")[0].strip().lower()
    if declared_mime and declared_mime not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported MIME type. Allowed types: PDF, JPG, JPEG, PNG.",
        )

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    # Read one byte past limit to detect oversized uploads reliably
    content = await upload.read(max_bytes + 1)

    if len(content) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File exceeds the maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB} MB.",
        )

    detected_mime = _detect_magic_mime(content)
    expected_mime = ALLOWED_EXTENSIONS[ext]
    if detected_mime is None or detected_mime != expected_mime:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="File content does not match the allowed file type.",
        )

    _validate_actual_content(content, detected_mime)

    storage_filename = f"{uuid4().hex}{ext}"
    destination = resolve_stored_file(storage_filename)
    destination.write_bytes(content)

    return display_name, storage_filename, detected_mime, len(content)


def delete_stored_file(storage_filename: str) -> None:
    """Securely delete a stored prescription document if it exists."""
    try:
        path = resolve_stored_file(storage_filename)
    except HTTPException:
        return
    if path.is_file():
        path.unlink(missing_ok=True)
