"""Validation and text extraction for uploaded documents."""
import os

from django.conf import settings
from rest_framework.exceptions import ValidationError

MAX_CHARS = 200_000


def validate_and_extract(uploaded):
    ext = os.path.splitext(uploaded.name)[1].lower().lstrip(".")
    if ext not in settings.DOCUMENT_ALLOWED_EXTENSIONS:
        raise ValidationError({"file": ["Unsupported file type. Upload a PDF, DOCX, TXT or MD file."]})
    if uploaded.size > settings.DOCUMENT_MAX_BYTES:
        raise ValidationError({"file": [f"File too large (max {settings.DOCUMENT_MAX_BYTES // 1024 // 1024} MB)."]})
    head = uploaded.read(8)
    uploaded.seek(0)
    if (ext == "pdf" and not head.startswith(b"%PDF")) or (ext == "docx" and not head.startswith(b"PK")):
        raise ValidationError({"file": ["The file content does not match its extension."]})
    try:
        if ext == "pdf":
            from pypdf import PdfReader
            text = "\n".join((pg.extract_text() or "") for pg in PdfReader(uploaded).pages[:100])
        elif ext == "docx":
            import docx
            text = "\n".join(par.text for par in docx.Document(uploaded).paragraphs)
        else:
            text = uploaded.read().decode("utf-8", errors="replace")
    except Exception:
        raise ValidationError({"file": ["I couldn't read that file. It may be damaged or password protected."]})
    finally:
        uploaded.seek(0)
    text = text.replace("\x00", "").strip()[:MAX_CHARS]
    if not text:
        raise ValidationError({"file": ["No readable text found (scanned PDFs are not supported)."]})
    return text
